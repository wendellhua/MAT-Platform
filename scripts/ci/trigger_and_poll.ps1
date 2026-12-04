<#
.SYNOPSIS
    MAT-Platform CI 回归触发与轮询示例脚本（PowerShell 5.1+ / FR-F15-03）
.DESCRIPTION
    通过 X-API-Token 调用 POST /api/v1/ci/trigger（支持 wait=true 短等待 55s），
    如返回 HTTP 202 则每 5 秒轮询 GET /api/v1/ci/tasks/{id}（网络异常指数退避），
    最终输出 summary.json 并根据 risk_level 决定退出码（HIGH 风险返回 1）。
#>
param(
    [Parameter(Mandatory = $true)][string]$ServerUrl,
    [Parameter(Mandatory = $true)][string]$ApiToken,
    [Parameter(Mandatory = $true)][string]$SuiteId,
    [string]$AppId = "",
    [string]$DeviceTag = "",
    [int]$TimeoutSeconds = 1800
)

$ErrorActionPreference = "Stop"
$Headers = @{ "X-API-Token" = $ApiToken; "Content-Type" = "application/json" }
$Payload = @{
    app_id     = $AppId
    suite_id   = $SuiteId
    device_tag = $DeviceTag
    wait       = $true
} | ConvertTo-Json -Depth 5

$TriggerUrl = "$($ServerUrl.TrimEnd('/'))/api/v1/ci/trigger"
Write-Host "[MAT-CI] 触发回归任务: $TriggerUrl"

$Resp = Invoke-WebRequest -Uri $TriggerUrl -Method Post -Headers $Headers -Body $Payload -UseBasicParsing
$Data = $Resp.Content | ConvertFrom-Json

if ($Resp.StatusCode -eq 200 -and $Data.schema_version) {
    Write-Host "[MAT-CI] 任务在短等待内已完成，评分: $($Data.score) 风险: $($Data.risk_level)"
    if ($Data.risk_level -eq "HIGH") { exit 1 }
    exit 0
}

$TaskId = $Data.task_id
Write-Host "[MAT-CI] 任务已进入后台运行 (HTTP $($Resp.StatusCode)), task_id=$TaskId，开始轮询..."

$Deadline = (Get-Date).AddSeconds($TimeoutSeconds)
$Backoff = 5
while ((Get-Date) -lt $Deadline) {
    Start-Sleep -Seconds $Backoff
    try {
        $Poll = Invoke-RestMethod -Uri "$($ServerUrl.TrimEnd('/'))/api/v1/ci/tasks/$TaskId" -Headers $Headers -Method Get
        $Backoff = 5
        if ($Poll.status -eq "FINISHED" -or $Poll.status -eq "CANCELLED") {
            Write-Host "[MAT-CI] 任务结束: status=$($Poll.status) score=$($Poll.score) risk=$($Poll.risk_level)"
            $Poll | ConvertTo-Json -Depth 6
            if ($Poll.risk_level -eq "HIGH") { exit 1 }
            exit 0
        }
        Write-Host "[MAT-CI] 进行中: status=$($Poll.status) ($($Poll.progress.done)/$($Poll.progress.total))"
    } catch {
        Write-Warning "[MAT-CI] 轮询网络波动: $_，${Backoff}s 后重试"
        $Backoff = [Math]::Min(30, $Backoff * 2)
    }
}

Write-Error "[MAT-CI] 超过 ${TimeoutSeconds}s 仍未完成"
exit 2
