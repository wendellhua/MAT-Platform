<template>
  <div class="login-shell">
    <section class="login-left">
      <div class="brand-row">
        <div class="brand-mark">MAT</div>
        <div>
          <div class="brand-name">MAT-Platform</div>
          <div class="brand-desc">移动端智能 UI 自动化测试平台 · v4.3</div>
        </div>
      </div>
      <div class="hero">
        <h1>AI 负责探索与判定，<br />代码负责确定性回放。</h1>
        <p>在单台 Windows 主机上完成 Android 真机接入、确定性 0-Token 回归、受控 AI 自愈、智能断言与连续自动探索。</p>
      </div>
      <div class="foot-meta">Windows 11/10 x64 · Android 7.0+ · SQLite WAL</div>
    </section>

    <section class="login-right">
      <div class="login-card">
        <h2>登录工作台</h2>
        <p class="sub">单管理员认证（JWT 12 小时有效）</p>
        <el-form label-position="top" @submit.prevent="onSubmit">
          <el-form-item label="管理员账号">
            <el-input v-model="username" placeholder="admin" />
          </el-form-item>
          <el-form-item label="登录密码">
            <el-input v-model="password" type="password" show-password placeholder="请输入密码" />
          </el-form-item>
          <el-alert v-if="errorMsg" :title="errorMsg" type="error" show-icon :closable="false" style="margin-bottom: 14px" />
          <el-button type="primary" native-type="submit" :loading="loading" style="width: 100%">
            进入平台
          </el-button>
        </el-form>
      </div>
    </section>
  </div>
</template>

<script setup lang="ts">
import { ref } from "vue";
import { useRouter } from "vue-router";
import { useAppStore } from "../stores/app";

const router = useRouter();
const store = useAppStore();
const username = ref("admin");
const password = ref("demo123");
const loading = ref(false);
const errorMsg = ref("");

async function onSubmit() {
  errorMsg.value = "";
  loading.value = true;
  try {
    await store.login(username.value, password.value);
    await router.push("/overview");
  } catch (err: any) {
    errorMsg.value = err?.message || "登录失败";
  } finally {
    loading.value = false;
  }
}
</script>

<style scoped>
.login-shell {
  min-height: 100vh;
  display: grid;
  grid-template-columns: minmax(360px, 45%) 1fr;
}
.login-left {
  background: radial-gradient(circle at 12% 18%, rgba(20, 184, 166, 0.22), transparent 48%), #0f172a;
  color: #f8fafc;
  padding: 48px;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
}
.brand-row {
  display: flex;
  align-items: center;
  gap: 12px;
}
.brand-mark {
  width: 38px;
  height: 38px;
  border-radius: 10px;
  background: linear-gradient(135deg, #14b8a6, #0d7a72);
  display: grid;
  place-items: center;
  font-weight: 800;
}
.brand-name {
  font-weight: 700;
  font-size: 16px;
}
.brand-desc {
  color: #94a3b8;
  font-size: 12px;
}
.hero h1 {
  font-size: 32px;
  line-height: 1.25;
  margin-bottom: 14px;
}
.hero p {
  color: #94a3b8;
  max-width: 420px;
}
.foot-meta {
  color: #64748b;
  font-size: 12px;
}
.login-right {
  display: grid;
  place-items: center;
  padding: 32px;
  background: var(--bg-canvas);
}
.login-card {
  width: min(400px, 100%);
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 14px;
  padding: 32px;
  box-shadow: 0 10px 28px rgba(15, 23, 42, 0.08);
}
.login-card h2 {
  margin: 0 0 6px;
}
.sub {
  margin: 0 0 22px;
  color: var(--ink-secondary);
  font-size: 13px;
}
</style>
