"""Device discovery, per-device DeviceRunner threads, job execution, and remote JPEG push (F02 / F03 / F06 / F08)."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import logging
import queue
import threading
import time
from pathlib import Path
from typing import Any

import adbutils
import httpx
import yaml

from mat_shared.dsl.models import MobileDSLCase
from mat_shared.dsl.vars import VariableContext
from mat_shared.ui.models import DeviceInfo
from mat_worker.config import WorkerSettings
from mat_worker.drivers.android import AndroidDriver
from mat_worker.executor.engine import CaseExecutor, StepExecutionRecord
from mat_worker.executor.healer import RemoteHealer, ServerAIProxy
from mat_worker.executor.locator import DisabledHealer
from mat_worker.explorer.engine import BoundedExplorer
from mat_worker.pool.exec_logger import WorkerExecLogger
from mat_worker.pool.installer import install_apk_with_resilience
from mat_worker.pool.logcat import LogcatCollector
from mat_worker.vision.executor import VisionExecutor

logger = logging.getLogger(__name__)


class DeviceRunner:
    """Dedicated synchronous thread owning a single Android device's u2 connection."""

    def __init__(
        self,
        serial: str,
        loop: asyncio.AbstractEventLoop,
        emit_coro: Any,
        vision: VisionExecutor,
        settings: WorkerSettings,
    ) -> None:
        self.serial = serial
        self._loop = loop
        self._emit_coro = emit_coro
        self._vision = vision
        self._settings = settings
        self._exec_log = WorkerExecLogger(settings.aa_server_url, settings.aa_worker_token)
        self.driver = AndroidDriver(serial)
        self.logcat = LogcatCollector(serial)
        self._cmd_q: queue.Queue[tuple[str, dict[str, Any]]] = queue.Queue()
        self._stop = threading.Event()
        self._cancel_events: dict[str, threading.Event] = {}
        self._active_explorers: dict[str, BoundedExplorer] = {}
        self._remote_session_id: str | None = None
        self.status: str = "OFFLINE"
        self.status_reason: str = ""
        self.info: DeviceInfo | None = None
        self._thread = threading.Thread(target=self._run_loop, name=f"runner-{serial}", daemon=True)

    def start(self) -> None:
        self.logcat.start()
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        for ev in self._cancel_events.values():
            ev.set()
        self._remote_session_id = None
        self.logcat.stop()

    def enqueue(self, cmd_type: str, payload: dict[str, Any]) -> None:
        self._cmd_q.put((cmd_type, payload))

    def request_cancel(self, task_run_id: str) -> None:
        ev = self._cancel_events.setdefault(task_run_id, threading.Event())
        ev.set()

    def control_exploration(self, exploration_id: str, command: str) -> None:
        exp = self._active_explorers.get(exploration_id)
        if exp is None:
            return
        if command == "PAUSE":
            exp.pause()
        elif command == "RESUME":
            exp.resume()
        elif command == "STOP":
            exp.stop()

    def _handle_explore_job(self, payload: dict[str, Any]) -> None:
        exp_id = str(payload.get("exploration_id") or "")
        project_id = str(payload.get("project_id") or "")
        task_id = str(payload.get("task_id") or "")
        app_id = str(payload.get("app_id") or "")
        cfg = payload.get("config") or {}
        rules = payload.get("project_rules") or {}
        headers = {"X-Worker-Token": self._settings.aa_worker_token}
        base = self._settings.aa_server_url.rstrip("/")

        self.status = "BUSY"

        # Install target APK before exploration if source is REPO or URL (with OEM popup watcher, retries & fallback)
        pkg = payload.get("package") or {}
        exp_install_strategy = str(pkg.get("install_strategy") or "LAUNCH_ONLY")
        if pkg.get("id") and exp_install_strategy in ("CLEAN_INSTALL", "UPGRADE_INSTALL"):
            try:
                apk_path = self._download_apk_cached(pkg["id"], pkg.get("sha256") or "")
            except Exception as exc:
                dl_err = f"下载被测 APK 失败：{str(exc)[:240]}"
                self._exec_log.log(
                    module="EXPLORE",
                    event_code="APK_DOWNLOAD_FAIL",
                    message=dl_err,
                    level="ERROR",
                    project_id=project_id,
                    task_id=task_id,
                    exploration_id=exp_id,
                    device_serial=self.serial,
                )
                try:
                    with httpx.Client(timeout=15.0) as client:
                        client.post(
                            f"{base}/internal/explore/report",
                            headers=headers,
                            json={
                                "exploration_id": exp_id,
                                "event": "FINISH",
                                "payload": {"status": "FAILED", "reason": dl_err},
                            },
                        )
                except Exception:
                    pass
                self.status = "IDLE"
                return

            def _exp_install_log(lvl: str, ev_code: str, msg: str, detail: dict[str, Any]) -> None:
                self._exec_log.log(
                    module="EXPLORE",
                    event_code=ev_code,
                    message=msg,
                    level=lvl,
                    detail=detail,
                    project_id=project_id,
                    task_id=task_id,
                    exploration_id=exp_id,
                    device_serial=self.serial,
                )

            outcome = install_apk_with_resilience(
                self.driver,
                apk_path=str(apk_path),
                app_id=app_id,
                install_strategy=exp_install_strategy,
                target_version_code=pkg.get("version_code"),
                grant_permissions=True,
                on_log=_exp_install_log,
            )
            if not outcome.ok:
                try:
                    with httpx.Client(timeout=15.0) as client:
                        client.post(
                            f"{base}/internal/explore/report",
                            headers=headers,
                            json={
                                "exploration_id": exp_id,
                                "event": "FINISH",
                                "payload": {"status": "FAILED", "reason": outcome.message},
                            },
                        )
                except Exception:
                    pass
                self.status = "IDLE"
                return

        def _plan_fn(req: dict[str, Any]) -> dict[str, Any]:
            try:
                with httpx.Client(timeout=70.0) as client:
                    r = client.post(
                        f"{base}/internal/agent/explore-step",
                        headers=headers,
                        json={
                            "project_id": project_id,
                            "exploration_id": exp_id,
                            "task_id": task_id,
                            **req,
                        },
                    )
                    if r.status_code == 200:
                        return r.json()
            except Exception as exc:
                logger.warning("explore-step call failed: %s", exc)
            return {"control_plan": []}

        def _report_fn(event: str, p: dict[str, Any]) -> None:
            try:
                with httpx.Client(timeout=20.0) as client:
                    client.post(
                        f"{base}/internal/explore/report",
                        headers=headers,
                        json={"exploration_id": exp_id, "event": event, "payload": p},
                    )
            except Exception as exc:
                logger.debug("explore report %s failed: %s", event, exc)

        # Gap 8: Run optional pre-exploration login subcase if configured (FR-F12-01)
        explore_account = payload.get("explore_account")
        login_dsl_raw = payload.get("login_case_dsl")
        if login_dsl_raw:
            try:
                login_case = MobileDSLCase.model_validate(login_dsl_raw)
                pre_accounts: dict[str, dict[str, str]] = {}
                if isinstance(explore_account, dict) and explore_account.get("alias"):
                    pre_accounts[str(explore_account["alias"])] = {
                        "username": str(explore_account.get("username") or ""),
                        "password": str(explore_account.get("password") or ""),
                    }
                login_ctx = VariableContext(
                    case_vars=login_case.variables,
                    env_credential=payload.get("env_credential") or {},
                    accounts=pre_accounts,
                )
                CaseExecutor(
                    self.driver,
                    self._vision,
                    project_rules=rules,
                    logcat_tail_fn=self.logcat.tail,
                ).execute_case(login_case, login_ctx)
            except Exception as exc:
                logger.warning("Pre-exploration login subcase failed: %s", exc)

        def _acquire_account_on_demand() -> dict[str, Any] | None:
            try:
                with httpx.Client(timeout=15.0) as client:
                    r = client.post(
                        f"{base}/internal/explore/acquire-account",
                        headers=headers,
                        json={
                            "project_id": project_id,
                            "task_run_id": str(payload.get("task_run_id") or ""),
                            "exploration_id": exp_id,
                            "account_tag": cfg.get("account_tag") or None,
                        },
                    )
                    if r.status_code == 200:
                        data = r.json()
                        if data.get("acquired") and data.get("account"):
                            return dict(data["account"])
            except Exception as exc:
                logger.debug("acquire-account call failed: %s", exc)
            return None

        def _explore_log_fn(lvl: str, ev_code: str, msg: str, detail: dict[str, Any]) -> None:
            self._exec_log.log(
                module="EXPLORE",
                event_code=ev_code,
                message=msg,
                level=lvl,
                detail=detail,
                project_id=project_id,
                task_id=task_id,
                exploration_id=exp_id,
                device_serial=self.serial,
            )

        def _upload_explore_image(tag: str, raw_img: bytes) -> str:
            import json as _json

            from mat_worker.vision.executor import image_bytes_to_webp

            try:
                webp_bytes = image_bytes_to_webp(raw_img, quality=72)
                with httpx.Client(timeout=20.0) as client:
                    r = client.post(
                        f"{base}/internal/artifacts",
                        headers=headers,
                        data={
                            "meta_json": _json.dumps(
                                {
                                    "task_run_id": f"explore_{exp_id}",
                                    "case_run_id": "graph",
                                    "step_id": tag,
                                }
                            )
                        },
                        files=[("screenshot_after", (f"{tag}.webp", webp_bytes, "image/webp"))],
                    )
                    if r.status_code == 200:
                        return str(r.json().get("screenshot_after_path") or "")
            except Exception as exc:
                logger.debug("explore image upload %s failed: %s", tag, exc)
            return ""

        explorer = BoundedExplorer(
            self.driver,
            app_id=app_id,
            plan_fn=_plan_fn,
            report_fn=_report_fn,
            upload_image_fn=_upload_explore_image,
            logcat_tail_fn=self.logcat.tail,
            test_intent=str(payload.get("test_intent") or ""),
            max_steps=int(cfg.get("max_steps") or 80),
            max_duration_s=float(cfg.get("max_duration_min") or 20) * 60.0,
            token_budget=int(cfg.get("token_budget") or 200000),
            high_risk_words=rules.get("high_risk_words"),
            popup_rules=rules.get("popup_rules"),
            activity_blacklist=cfg.get("activity_blacklist") or [],
            fingerprint_aliases=payload.get("fingerprint_aliases") or {},
            explore_account=explore_account if isinstance(explore_account, dict) else None,
            acquire_account_fn=_acquire_account_on_demand,
            env_credential=payload.get("env_credential") or {},
            log_fn=_explore_log_fn,
        )
        self._active_explorers[exp_id] = explorer
        try:
            explorer.run()
        finally:
            self._active_explorers.pop(exp_id, None)
            self.status = "IDLE"

    def snapshot_dict(self) -> dict[str, Any]:
        info = self.info
        return {
            "serial": self.serial,
            "platform": "ANDROID",
            "driver_type": "ANDROID_U2",
            "connection_type": info.connection_type if info else "USB",
            "model": info.model if info else self.serial,
            "os_version": info.os_version if info else "",
            "api_level": info.api_level if info else None,
            "resolution": info.resolution if info else "",
            "abi": info.abi if info else "",
            "battery": info.battery if info else None,
            "status": self.status,
            "status_reason": self.status_reason,
            "capabilities": info.capabilities if info else [],
            "current_ime": info.current_ime if info else "",
            "hardware": (
                {
                    "brand": info.brand,
                    "manufacturer": info.manufacturer,
                    "market_name": info.market_name,
                    "model_code": info.model,
                    "device_code": info.device_code,
                    "soc_name": info.soc_name,
                    "soc_code": info.soc_code,
                    "board_platform": info.board_platform,
                    "cpu_cores": info.cpu_cores,
                    "gpu": info.gpu,
                    "ram_gb": info.ram_gb,
                }
                if info
                else {}
            ),
        }

    def _emit(self, msg_type: str, payload: dict[str, Any], reliable: bool = False) -> None:
        asyncio.run_coroutine_threadsafe(
            self._emit_coro(msg_type, payload, reliable=reliable), self._loop
        )

    def _run_self_check(self) -> dict[str, Any]:
        res = self.driver.self_check()
        self.status = res.status
        self.status_reason = res.reason
        if res.device_info is not None:
            self.info = res.device_info
        return {"ok": res.ok, "status": res.status, "reason": res.reason}

    def _download_apk_cached(self, package_id: str, expected_sha256: str) -> Path:
        cache_dir = Path(self._settings.aa_worker_cache_dir) / "apks"
        cache_dir.mkdir(parents=True, exist_ok=True)
        local_path = cache_dir / f"{expected_sha256 or package_id}.apk"
        if local_path.exists() and expected_sha256:
            h = hashlib.sha256(local_path.read_bytes()).hexdigest()
            if h == expected_sha256:
                return local_path

        url = f"{self._settings.aa_server_url.rstrip('/')}/internal/packages/{package_id}/download"
        headers = {"X-Worker-Token": self._settings.aa_worker_token}
        with (
            httpx.Client(timeout=300.0) as client,
            client.stream("GET", url, headers=headers) as resp,
        ):
            resp.raise_for_status()
            hasher = hashlib.sha256()
            tmp = local_path.with_suffix(".part")
            with tmp.open("wb") as f:
                for chunk in resp.iter_bytes(65536):
                    hasher.update(chunk)
                    f.write(chunk)
            actual = hasher.hexdigest()
            if expected_sha256 and actual != expected_sha256:
                tmp.unlink(missing_ok=True)
                raise RuntimeError("下载安装包 SHA256 校验不一致")
            tmp.replace(local_path)
        return local_path

    def _upload_step_artifacts(
        self,
        task_run_id: str,
        case_run_id: str,
        rec: StepExecutionRecord,
    ) -> dict[str, str]:
        import json as _json

        url = f"{self._settings.aa_server_url.rstrip('/')}/internal/artifacts"
        headers = {"X-Worker-Token": self._settings.aa_worker_token}
        meta = {
            "task_run_id": task_run_id,
            "case_run_id": case_run_id,
            "step_id": f"{rec.step_order:03d}_{rec.step_id}",
            "reuse_before_ref": rec.reuse_before_ref,
        }
        files: list[tuple[str, tuple[str, bytes, str]]] = []
        if rec.screenshot_before_webp:
            files.append(
                ("screenshot_before", ("before.webp", rec.screenshot_before_webp, "image/webp"))
            )
        if rec.screenshot_after_webp:
            files.append(
                ("screenshot_after", ("after.webp", rec.screenshot_after_webp, "image/webp"))
            )
        if rec.som_image_webp:
            files.append(("som_image", ("som.webp", rec.som_image_webp, "image/webp")))
        if rec.hierarchy_gz:
            files.append(
                ("hierarchy_gz", ("hierarchy.json.gz", rec.hierarchy_gz, "application/gzip"))
            )
        try:
            with httpx.Client(timeout=30.0) as client:
                resp = client.post(
                    url,
                    headers=headers,
                    data={"meta_json": _json.dumps(meta, ensure_ascii=False)},
                    files=files or None,
                )
                if resp.status_code == 200:
                    return resp.json()
        except Exception as exc:
            logger.warning("Failed to upload artifacts for step %s: %s", rec.step_id, exc)
        return {}

    def _handle_run_job(self, payload: dict[str, Any]) -> None:
        import json as _json

        task_id = str(payload.get("task_id") or "")
        task_run_id = str(payload.get("task_run_id") or "")
        pkg = payload.get("package") or {}
        install_strategy = str(pkg.get("install_strategy") or "LAUNCH_ONLY")
        case_runs_payload: list[dict[str, Any]] = payload.get("case_runs") or []
        subcases_raw: dict[str, Any] = payload.get("subcases") or {}
        rules: dict[str, Any] = payload.get("project_rules") or {}
        suite_vars: dict[str, Any] = payload.get("suite_vars") or {}
        accounts: dict[str, Any] = payload.get("accounts") or {}
        account_pools: dict[str, Any] = payload.get("account_pools") or {}
        env_credential: dict[str, Any] = payload.get("env_credential") or {}

        cancel_ev = self._cancel_events.setdefault(task_run_id, threading.Event())
        self.status = "BUSY"

        def _subcase_resolver(ref_id: str) -> MobileDSLCase | None:
            raw = subcases_raw.get(ref_id)
            if not raw:
                return None
            return MobileDSLCase.model_validate(
                yaml.safe_load(raw) if isinstance(raw, str) else raw
            )

        # 1. Install APK if requested (CLEAN_INSTALL / UPGRADE_INSTALL / LAUNCH_ONLY) with OEM resilience
        project_id_top = str(payload.get("project_id") or "")
        install_failed_msg = ""
        if pkg.get("id") and install_strategy in ("CLEAN_INSTALL", "UPGRADE_INSTALL"):
            app_id_pkg = str(pkg.get("app_id") or "")
            try:
                apk_path = self._download_apk_cached(pkg["id"], pkg.get("sha256") or "")
            except Exception as exc:
                install_failed_msg = f"下载被测 APK 失败：{str(exc)[:240]}"
                self._exec_log.log(
                    module="TASK",
                    event_code="APK_DOWNLOAD_FAIL",
                    message=install_failed_msg,
                    level="ERROR",
                    project_id=project_id_top,
                    task_id=task_id,
                    task_run_id=task_run_id,
                    device_serial=self.serial,
                )
            else:

                def _task_install_log(
                    lvl: str, ev_code: str, msg: str, detail: dict[str, Any]
                ) -> None:
                    self._exec_log.log(
                        module="TASK",
                        event_code=ev_code,
                        message=msg,
                        level=lvl,
                        detail=detail,
                        project_id=project_id_top,
                        task_id=task_id,
                        task_run_id=task_run_id,
                        device_serial=self.serial,
                    )

                outcome = install_apk_with_resilience(
                    self.driver,
                    apk_path=str(apk_path),
                    app_id=app_id_pkg,
                    install_strategy=install_strategy,
                    target_version_code=pkg.get("version_code"),
                    grant_permissions=bool(pkg.get("grant_permissions", True)),
                    on_log=_task_install_log,
                )
                if not outcome.ok:
                    install_failed_msg = outcome.message

        # 2. Execute case runs sequentially on this device
        setup_failed = False
        stop_on_fail = str(payload.get("fail_strategy") or "CONTINUE") == "STOP"
        any_case_failed = False
        final_run_status = "FINISHED"
        asset_cache: dict[tuple[str, str], bytes | None] = {}
        task_patrolled_pages: set[str] = set()
        task_l2_popup_checked: set[str] = set()
        try:
            for cr in case_runs_payload:
                cr_id = str(cr["case_run_id"])
                cr_case_id = str(cr.get("case_id") or "")
                is_setup = bool(cr.get("is_suite_setup"))

                if install_failed_msg:
                    self._emit(
                        "run_status",
                        {
                            "task_run_id": task_run_id,
                            "case_run_id": cr_id,
                            "status": "BLOCKED",
                            "category": "ENV_ISSUE",
                            "conclusion": install_failed_msg,
                            "duration_ms": 0,
                        },
                        reliable=True,
                    )
                    continue

                if cancel_ev.is_set():
                    self._emit(
                        "run_status",
                        {
                            "task_run_id": task_run_id,
                            "case_run_id": cr_id,
                            "status": "SKIPPED",
                            "conclusion": "任务已取消，剩余用例记为 SKIPPED",
                            "duration_ms": 0,
                        },
                        reliable=True,
                    )
                    final_run_status = "CANCELLED"
                    continue

                if setup_failed:
                    self._emit(
                        "run_status",
                        {
                            "task_run_id": task_run_id,
                            "case_run_id": cr_id,
                            "status": "BLOCKED",
                            "category": "ENV_ISSUE",
                            "conclusion": "套件前置用例失败，后续用例全部阻断",
                            "duration_ms": 0,
                        },
                        reliable=True,
                    )
                    continue

                # Gap 2 (PRD 7.1): Suite fail_strategy == STOP skips subsequent cases
                if stop_on_fail and any_case_failed:
                    self._emit(
                        "run_status",
                        {
                            "task_run_id": task_run_id,
                            "case_run_id": cr_id,
                            "status": "SKIPPED",
                            "conclusion": "套件配置遇失败停止，已跳过后续用例",
                            "duration_ms": 0,
                        },
                        reliable=True,
                    )
                    continue

                dsl_raw = cr.get("dsl") if "dsl" in cr else yaml.safe_load(cr["dsl_yaml"])
                dsl_case = MobileDSLCase.model_validate(dsl_raw)
                ctx = VariableContext(
                    suite_vars=suite_vars,
                    case_vars=dsl_case.variables,
                    dataset_row=cr.get("data_row") or {},
                    env_credential=env_credential,
                    accounts=accounts,
                    account_pools=account_pools,
                )

                def _on_step_done(rec: StepExecutionRecord, _cr_id: str = cr_id) -> str:
                    refs = self._upload_step_artifacts(task_run_id, _cr_id, rec)
                    self._emit(
                        "step_result",
                        {
                            "task_id": task_id,
                            "task_run_id": task_run_id,
                            "case_run_id": _cr_id,
                            "step_order": rec.step_order,
                            "step_id": rec.step_id,
                            "action": rec.action,
                            "desc_text": rec.desc_text,
                            "status": rec.status,
                            "locator_tier": rec.locator_tier,
                            "locator_used": rec.locator_used,
                            "locator_attempts": rec.locator_attempts,
                            "warnings": rec.warnings,
                            "l1_signals": rec.l1_signals,
                            "tap_point": rec.tap_point,
                            "vision_queue_ms": rec.vision_queue_ms,
                            "artifact_refs": refs,
                            "page_fingerprint": rec.page_fingerprint,
                            "heal_suggestion": rec.heal_suggestion,
                            "ai_assert_result": rec.ai_assert_result,
                            "ai_call_ids": rec.ai_call_ids,
                            "duration_ms": rec.duration_ms,
                            "started_at": rec.started_at,
                            "ended_at": rec.ended_at,
                        },
                        reliable=True,
                    )
                    return refs.get("screenshot_after_path", "")

                project_id = str(payload.get("project_id") or "")
                ai_proxy = ServerAIProxy(
                    server_url=self._settings.aa_server_url,
                    worker_token=self._settings.aa_worker_token,
                    project_id=project_id,
                    task_id=task_id,
                    case_run_id=cr_id,
                )
                healer = (
                    RemoteHealer(ai_proxy) if rules.get("heal_enabled", True) else DisabledHealer()
                )
                executor = CaseExecutor(
                    self.driver,
                    self._vision,
                    healer=healer,
                    ai_client=ai_proxy,
                    project_rules=rules,
                    subcase_resolver=_subcase_resolver,
                    logcat_tail_fn=self.logcat.tail,
                    on_step_done=_on_step_done,
                    shared_patrolled_pages=task_patrolled_pages,
                    shared_l2_popup_checked=task_l2_popup_checked,
                )

                # Gap 3: Wire Tier 3 CaseAsset template slice loader from Server /internal/case-assets
                def _load_template(asset_name: str, _cid: str = cr_case_id) -> bytes | None:
                    key = (_cid, asset_name)
                    if key in asset_cache:
                        return asset_cache[key]
                    try:
                        with httpx.Client(timeout=20.0) as client:
                            r = client.get(
                                f"{self._settings.aa_server_url.rstrip('/')}/internal/case-assets/{_cid}/{asset_name}",
                                headers={"X-Worker-Token": self._settings.aa_worker_token},
                            )
                            data = r.content if r.status_code == 200 else None
                    except Exception:
                        data = None
                    asset_cache[key] = data
                    return data

                executor.locator.template_loader = _load_template
                res = executor.execute_case(dsl_case, ctx, cancel_event=cancel_ev)

                # Retry once on failure (non-setup, non-cancelled) to detect flaky
                flaky = False
                if res.status == "FAILED" and not is_setup and not cancel_ev.is_set():
                    self._exec_log.log(
                        module="CASE_EXEC",
                        event_code="CASE_RETRY_FLAKY",
                        message=f"用例首次执行失败（{res.conclusion}），触发自动重跑 1 次排查 Flaky",
                        level="WARN",
                        project_id=project_id_top,
                        task_id=task_id,
                        task_run_id=task_run_id,
                        case_run_id=cr_id,
                        device_serial=self.serial,
                    )
                    retry_res = executor.execute_case(dsl_case, ctx, cancel_event=cancel_ev)
                    if retry_res.status in ("PASSED", "HEALED_PASS"):
                        res = retry_res
                        flaky = True

                # Upload hierarchy zip for this case_run
                hier_zip_path = ""
                if res.hierarchy_archive_zip:
                    try:
                        with httpx.Client(timeout=30.0) as client:
                            r = client.post(
                                f"{self._settings.aa_server_url.rstrip('/')}/internal/artifacts",
                                headers={"X-Worker-Token": self._settings.aa_worker_token},
                                data={
                                    "meta_json": _json.dumps(
                                        {
                                            "task_run_id": task_run_id,
                                            "case_run_id": cr_id,
                                            "step_id": "archive",
                                        }
                                    )
                                },
                                files=[
                                    (
                                        "hierarchy_zip",
                                        (
                                            "hierarchies.zip",
                                            res.hierarchy_archive_zip,
                                            "application/zip",
                                        ),
                                    )
                                ],
                            )
                            if r.status_code == 200:
                                hier_zip_path = r.json().get("hierarchy_archive_path", "")
                    except Exception:
                        pass

                self._emit(
                    "run_status",
                    {
                        "task_run_id": task_run_id,
                        "case_run_id": cr_id,
                        "status": res.status,
                        "category": res.category,
                        "conclusion": res.conclusion,
                        "is_flaky": flaky,
                        "cancelled_at_step_id": res.cancelled_at_step_id,
                        "hierarchy_archive_path": hier_zip_path,
                        "duration_ms": res.duration_ms,
                    },
                    reliable=True,
                )
                if is_setup and res.status not in ("PASSED", "HEALED_PASS"):
                    setup_failed = True
                if not is_setup and res.status == "FAILED":
                    any_case_failed = True
                if res.status == "SKIPPED":
                    final_run_status = "CANCELLED"
        finally:
            log_file_path = ""
            try:
                log_bytes = "\n".join(self.logcat.tail(4000)).encode("utf-8", errors="replace")
                with httpx.Client(timeout=30.0) as client:
                    r = client.post(
                        f"{self._settings.aa_server_url.rstrip('/')}/internal/artifacts",
                        headers={"X-Worker-Token": self._settings.aa_worker_token},
                        data={
                            "meta_json": _json.dumps(
                                {"task_run_id": task_run_id, "case_run_id": "run", "step_id": "log"}
                            )
                        },
                        files=[("log_file", ("logcat.log", log_bytes, "text/plain"))],
                    )
                    if r.status_code == 200:
                        log_file_path = r.json().get("log_file_path", "")
            except Exception:
                pass

            self._cancel_events.pop(task_run_id, None)
            self.status = "IDLE"
            self._emit(
                "run_status",
                {
                    "task_run_id": task_run_id,
                    "status": final_run_status,
                    "log_file_path": log_file_path,
                },
                reliable=True,
            )

    def _handle_action(self, payload: dict[str, Any]) -> None:
        req_id = str(payload.get("request_id") or "")
        action = str(payload.get("action") or "")
        params = payload.get("params") or {}
        try:
            data: dict[str, Any] = {}
            if action == "self_check":
                data = self._run_self_check()
            elif action == "reconnect":
                self.driver._u2 = None
                data = self._run_self_check()
            elif action == "wake_unlock":
                self.driver.unlock_swipe()
                data = {"done": True}
            elif action == "stop_app":
                app_id = str(params.get("app_id") or "")
                if app_id:
                    self.driver.stop(app_id)
                data = {"stopped": app_id}
            elif action == "clear_data":
                app_id = str(params.get("app_id") or "")
                if app_id:
                    self.driver.clear_data(app_id)
                data = {"cleared": app_id}
            elif action == "grant_permissions":
                app_id = str(params.get("app_id") or "")
                perms = list(params.get("perms") or [])
                if app_id and perms:
                    self.driver.grant_permissions(app_id, perms)
                data = {"granted": len(perms)}
            elif action == "restore_ime":
                self.driver.restore_ime()
                data = {"current_ime": self.driver.current_ime()}
            elif action == "logcat":
                lines = int(params.get("lines") or 200)
                data = {"lines": self.logcat.tail(lines)}
            elif action == "list_packages":
                raw_3p = self.driver._shell("pm list packages -3")
                third_party = sorted(
                    line.removeprefix("package:").strip()
                    for line in raw_3p.splitlines()
                    if line.strip().startswith("package:")
                )
                common_sys = ["com.android.settings", "com.android.chrome"]
                data = {"third_party": third_party, "common": common_sys}
            elif action == "snapshot":
                jpg = self.driver.screenshot(quality=75)
                tree = self.driver.hierarchy()
                page = self.driver.current_page()
                data = {
                    "width": self.driver._screen_w,
                    "height": self.driver._screen_h,
                    "page": page.model_dump(),
                    "screenshot_b64": base64.b64encode(jpg).decode("ascii"),
                    "hierarchy": tree.model_dump(),
                }
            else:
                raise ValueError(f"Unsupported action: {action}")
            self._emit(
                "device_action_result",
                {
                    "request_id": req_id,
                    "device_serial": self.serial,
                    "action": action,
                    "ok": True,
                    "data": data,
                },
            )
        except Exception as exc:
            self._emit(
                "device_action_result",
                {
                    "request_id": req_id,
                    "device_serial": self.serial,
                    "action": action,
                    "ok": False,
                    "error": str(exc),
                },
            )

    def _handle_remote_input(self, payload: dict[str, Any]) -> None:
        kind = str(payload.get("kind") or "")
        w = max(1, self.driver._screen_w)
        h = max(1, self.driver._screen_h)
        try:
            if kind == "tap":
                px = (
                    int(float(payload["x"]) * w)
                    if float(payload["x"]) <= 1.0
                    else int(payload["x"])
                )
                py = (
                    int(float(payload["y"]) * h)
                    if float(payload["y"]) <= 1.0
                    else int(payload["y"])
                )
                self.driver.tap(px, py)
            elif kind == "swipe":
                x1 = (
                    int(float(payload["x"]) * w)
                    if float(payload["x"]) <= 1.0
                    else int(payload["x"])
                )
                y1 = (
                    int(float(payload["y"]) * h)
                    if float(payload["y"]) <= 1.0
                    else int(payload["y"])
                )
                x2 = (
                    int(float(payload["x2"]) * w)
                    if float(payload["x2"]) <= 1.0
                    else int(payload["x2"])
                )
                y2 = (
                    int(float(payload["y2"]) * h)
                    if float(payload["y2"]) <= 1.0
                    else int(payload["y2"])
                )
                self.driver.swipe(x1, y1, x2, y2, int(payload.get("duration_ms") or 300))
            elif kind == "text":
                self.driver.input_text(str(payload.get("text") or ""), clear=False)
            elif kind == "key":
                self.driver.press_key(str(payload.get("key") or "BACK"))
        except Exception as exc:
            logger.warning("Remote input %s failed on %s: %s", kind, self.serial, exc)
            self._exec_log.log(
                module="DEBUG",
                event_code="DEBUG_REMOTE_INPUT_FAIL",
                message=f"远控输入 {kind} 执行异常：{exc}",
                level="ERROR",
                detail={"kind": kind, "error": str(exc)[:300]},
                device_serial=self.serial,
            )

    def _run_loop(self) -> None:
        self._run_self_check()
        last_frame_ts = 0.0
        last_info_ts = time.time()
        error_retry_count = 0
        next_error_retry_ts = time.time() + 15.0 if self.status == "ERROR" else 0.0

        while not self._stop.is_set():
            try:
                cmd_type, payload = self._cmd_q.get(timeout=0.12)
                if cmd_type == "device_action":
                    self._handle_action(payload)
                    if self.status == "IDLE":
                        error_retry_count = 0
                        next_error_retry_ts = 0.0
                    elif self.status == "ERROR":
                        next_error_retry_ts = time.time() + 15.0
                elif cmd_type == "run_job":
                    self._handle_run_job(payload)
                elif cmd_type == "explore_job":
                    self._handle_explore_job(payload)
                elif cmd_type == "remote_start":
                    self._remote_session_id = str(payload.get("session_id") or "")
                elif cmd_type == "remote_stop":
                    self._remote_session_id = None
                    self.driver.restore_ime()
                elif cmd_type == "remote_input":
                    self._handle_remote_input(payload)
            except queue.Empty:
                pass

            now = time.time()
            # Auto-recovery self-check when device hit transient ERROR on boot (e.g. emulator u2 cold start)
            if (
                self.status == "ERROR"
                and not self._remote_session_id
                and error_retry_count < 5
                and now >= next_error_retry_ts
            ):
                error_retry_count += 1
                logger.info("Auto-recover self-check #%d on %s", error_retry_count, self.serial)
                self.driver._u2 = None
                res = self._run_self_check()
                if res.get("ok"):
                    error_retry_count = 0
                    next_error_retry_ts = 0.0
                    self._exec_log.log(
                        module="DEBUG",
                        event_code="DEBUG_AUTO_RECOVER",
                        message=f"设备 {self.serial} 自动自愈复检通过，已恢复 IDLE",
                        device_serial=self.serial,
                    )
                else:
                    backoff = min(60.0, 15.0 * error_retry_count)
                    next_error_retry_ts = now + backoff

            if self._remote_session_id and now - last_frame_ts >= 0.25:
                try:
                    jpg = self.driver.screenshot(quality=60)
                    self._emit(
                        "remote_frame",
                        {
                            "session_id": self._remote_session_id,
                            "serial": self.serial,
                            "width": self.driver._screen_w,
                            "height": self.driver._screen_h,
                            "jpeg_base64": base64.b64encode(jpg).decode("ascii"),
                        },
                    )
                    last_frame_ts = now
                except Exception as exc:
                    logger.debug("Remote frame failed on %s: %s", self.serial, exc)
                    last_frame_ts = now + 1.0

            if now - last_info_ts >= 30.0 and not self._remote_session_id:
                try:
                    self.info = self.driver.device_info()
                except Exception:
                    pass
                last_info_ts = now


class DevicePoolManager:
    """Discovers adb devices every 3s, detects adb server conflicts, manages DeviceRunners."""

    def __init__(
        self,
        loop: asyncio.AbstractEventLoop,
        emit_coro: Any,
        settings: WorkerSettings,
    ) -> None:
        self._loop = loop
        self._emit_coro = emit_coro
        self._settings = settings
        self.vision = VisionExecutor(
            max_concurrency=settings.aa_vision_max_concurrency,
            intra_op_threads=settings.aa_onnx_intra_op_threads,
        )
        self._runners: dict[str, DeviceRunner] = {}
        self._wireless_targets: dict[str, int] = {}  # address -> consecutive reconnect attempts
        self._prev_count = 0

    def adb_server_version(self) -> str:
        try:
            return str(adbutils.adb.server_version())
        except Exception:
            return ""

    def list_device_snapshots(self) -> list[dict[str, Any]]:
        return [r.snapshot_dict() for r in self._runners.values()]

    def get_runner(self, serial: str) -> DeviceRunner | None:
        return self._runners.get(serial)

    def poll_once(self) -> None:
        try:
            online_serials = {d.serial for d in adbutils.adb.list() if d.state == "device"}
        except Exception as exc:
            logger.warning("adb device polling failed: %s", exc)
            return

        if self._prev_count >= 2 and len(online_serials) == 0:
            asyncio.run_coroutine_threadsafe(
                self._emit_coro(
                    "device_event",
                    {
                        "event": "ADB_CONFLICT",
                        "serial": "",
                        "detail": "检测到多台设备同时掉线，可能存在多版本 adb server 冲突，请检查 PATH",
                    },
                ),
                self._loop,
            )
        self._prev_count = len(online_serials)

        for serial in online_serials:
            if serial not in self._runners:
                logger.info("Discovered Android device: %s", serial)
                runner = DeviceRunner(
                    serial, self._loop, self._emit_coro, self.vision, self._settings
                )
                self._runners[serial] = runner
                runner.start()

        for serial in list(self._runners.keys()):
            if serial not in online_serials:
                logger.info("Android device detached: %s", serial)
                runner = self._runners.pop(serial)
                runner.stop()
                if ":" in serial and serial not in self._wireless_targets:
                    self._wireless_targets[serial] = 0

        # FR-F02-03: Auto-reconnect dropped wireless devices up to 3 times
        for addr in list(self._wireless_targets.keys()):
            if addr in online_serials:
                self._wireless_targets[addr] = 0
                continue
            tries = self._wireless_targets[addr]
            if tries >= 3:
                self._wireless_targets.pop(addr, None)
                continue
            self._wireless_targets[addr] = tries + 1
            try:
                out = adbutils.adb.connect(addr, timeout=6.0)
                if "connected" in out.lower() and "failed" not in out.lower():
                    logger.info("Wireless device %s auto-reconnected (attempt %d)", addr, tries + 1)
                    self._wireless_targets[addr] = 0
            except Exception:
                pass

    def connect_wireless(self, address: str) -> dict[str, Any]:
        out = adbutils.adb.connect(address, timeout=10.0)
        ok = (
            "connected" in out.lower()
            and "cannot" not in out.lower()
            and "failed" not in out.lower()
        )
        if ok:
            self._wireless_targets[address] = 0
            self.poll_once()
        return {"ok": ok, "output": out}

    def stop_all(self) -> None:
        for runner in list(self._runners.values()):
            runner.stop()
        self._runners.clear()
