<script setup lang="ts">
import ConsolePageHeader from "@/modules/console/components/ConsolePageHeader.vue";
import MetricCard from "@/modules/console/components/MetricCard.vue";
import StatusBadge from "@/modules/console/components/StatusBadge.vue";

const operations = [
  ["登录系统", "用户认证", "2026-07-08 10:24:31", "成功", "10.10.12.8"],
  ["查询知识库：企业知识库", "智能对话", "2026-07-08 10:23:18", "成功", "10.10.12.8"],
  ["上传文档：产品规格书 v2.1.pdf", "知识库管理", "2026-07-08 09:58:42", "成功", "10.10.12.8"],
  ["创建数据集：产品碳价数据集", "数据集", "2026-07-07 17:14:09", "成功", "10.10.12.8"],
  ["修改用户角色：user_zhang", "权限管理", "2026-07-07 16:01:33", "成功", "10.10.12.8"],
  ["导出查询结果", "数据管理", "2026-07-07 15:42:27", "成功", "10.10.12.8"],
];

const notifyItems = ["站内消息通知", "邮件通知", "操作完成通知", "安全警报通知"];
const securityItems = [
  ["修改密码", "定期更新密码有助于保护账户安全", "修改密码"],
  ["二步验证 (2FA)", "为账户增加二次验证，登录更安全", "toggle"],
  ["登录保护", "检测到异常登录时，发送邮件通知", "toggle"],
  ["API Key 管理", "管理您的 API Key，用于第三方集成", "管理 API Key"],
  ["会话管理", "查看并管理已登录的设备与会话", "管理会话"],
];
</script>

<template>
  <div class="profile-page">
    <ConsolePageHeader
      title="个人中心"
      subtitle="管理您的个人信息、账号安全、偏好设置与通知设置。"
    />

    <section class="profile-hero">
      <div class="avatar-block">
        <div class="avatar">A</div>
        <StatusBadge tone="success">在线</StatusBadge>
      </div>
      <div class="profile-copy">
        <div>
          <h2>admin <StatusBadge tone="info">知识管理员</StatusBadge></h2>
        </div>
        <dl>
          <div><dt>角色</dt><dd>超级管理员</dd></div>
          <div><dt>部门</dt><dd>技术部 / 平台组</dd></div>
          <div><dt>邮箱</dt><dd>admin@dhe.com</dd></div>
          <div><dt>最后登录时间</dt><dd>2026-07-08 10:24:31 ｜ 中国标准时间 (UTC+8)</dd></div>
          <div><dt>账号状态</dt><dd class="ok">正常</dd></div>
        </dl>
      </div>
      <button class="ghost-btn" type="button">编辑资料</button>
    </section>

    <section class="metric-grid">
      <MetricCard icon="database" label="已绑定设备" value="6" delta="查看与管理设备" tone="success" />
      <MetricCard icon="gauge" label="最近操作" value="28" delta="7 天内操作记录" tone="blue" />
      <MetricCard icon="bell" label="通知未读" value="12" delta="查看全部通知" tone="warning" />
      <MetricCard icon="shield" label="权限组数量" value="5" delta="查看权限组" tone="purple" />
    </section>

    <section class="settings-grid">
      <article class="settings-card profile-form">
        <h3>基本资料</h3>
        <label><span>用户名</span><input value="admin" disabled></label>
        <label><span>姓名</span><input value="系统管理员"></label>
        <label><span>手机号</span><input value="138****5678"></label>
        <label><span>邮箱</span><input value="admin@dhe.com"></label>
        <label><span>职位</span><input value="平台负责人"></label>
        <label><span>部门</span><input value="技术部 / 平台组"></label>
        <label><span>时区</span><select><option>(UTC+08:00) 北京、重庆、香港特别行政区、乌鲁木齐</option></select></label>
        <label><span>语言</span><select><option>简体中文</option></select></label>
        <button class="save-btn" type="button">保存更改</button>
      </article>

      <article class="settings-card">
        <h3>安全设置</h3>
        <div v-for="item in securityItems" :key="item[0]" class="setting-row">
          <div>
            <strong>{{ item[0] }}</strong>
            <p>{{ item[1] }}</p>
          </div>
          <button v-if="item[2] !== 'toggle'" class="ghost-btn" type="button">{{ item[2] }}</button>
          <span v-else class="switch on" aria-hidden="true" />
        </div>
      </article>

      <article class="settings-card">
        <h3>偏好设置</h3>
        <label><span>默认工作台</span><select><option>总览</option></select></label>
        <label><span>默认知识库</span><select><option>企业知识库</option></select></label>
        <label><span>每页显示数量</span><select><option>20 条</option></select></label>
        <div class="setting-row">
          <div><strong>深色模式</strong><p>切换界面为深色主题</p></div>
          <span class="switch" aria-hidden="true" />
        </div>
        <div class="setting-row">
          <div><strong>SSE 流式输出</strong><p>启用 SSE 流式输出，获得更快响应</p></div>
          <span class="switch on" aria-hidden="true" />
        </div>
        <div class="setting-row">
          <div><strong>自动保存对话</strong><p>对话内容自动保存到历史记录</p></div>
          <span class="switch on" aria-hidden="true" />
        </div>
      </article>
    </section>

    <section class="lower-grid">
      <article class="settings-card">
        <h3>通知设置</h3>
        <div v-for="item in notifyItems" :key="item" class="setting-row">
          <div><strong>{{ item }}</strong><p>接收对应的系统活动与消息</p></div>
          <span class="switch on" aria-hidden="true" />
        </div>
      </article>

      <article class="settings-card operation-card">
        <header>
          <h3>最近操作记录</h3>
          <a href="#">查看全部</a>
        </header>
        <table>
          <thead><tr><th>操作内容</th><th>模块</th><th>时间</th><th>结果</th><th>IP 地址</th></tr></thead>
          <tbody>
            <tr v-for="row in operations" :key="row[0] + row[2]">
              <td>{{ row[0] }}</td>
              <td>{{ row[1] }}</td>
              <td>{{ row[2] }}</td>
              <td class="ok">{{ row[3] }}</td>
              <td>{{ row[4] }}</td>
            </tr>
          </tbody>
        </table>
      </article>
    </section>
  </div>
</template>

<style scoped>
.profile-page {
  display: grid;
  gap: var(--console-section-gap);
}

.profile-hero,
.settings-card {
  border: 1px solid var(--console-border);
  border-radius: var(--console-card-radius);
  background: var(--console-card-bg);
  box-shadow: var(--console-card-shadow-soft);
}

.profile-hero {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto;
  gap: 24px;
  align-items: center;
  padding: 22px 26px;
}

.avatar-block {
  display: grid;
  justify-items: center;
  gap: 8px;
}

.avatar {
  display: grid;
  place-items: center;
  width: 72px;
  height: 72px;
  border-radius: 999px;
  background: linear-gradient(145deg, #dceee6, #f4f8f4);
  color: var(--console-primary);
  font-size: 29px;
  font-weight: 800;
}

h2,
h3 {
  margin: 0;
  color: var(--console-text-primary);
}

h2 {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 26px;
}

h3 {
  margin-bottom: 16px;
  font-size: 16px;
}

.profile-copy dl {
  display: grid;
  grid-template-columns: 1fr 1.2fr 1.1fr 1.8fr 0.8fr;
  gap: 18px;
  margin: 18px 0 0;
}

dt {
  color: var(--console-text-muted);
  font-size: 12px;
}

dd {
  margin: 5px 0 0;
  font-weight: 650;
}

.ok {
  color: var(--console-success);
}

.ghost-btn,
.save-btn {
  height: 34px;
  border: 1px solid var(--console-border-strong);
  border-radius: 8px;
  background: #fff;
  color: var(--console-text-primary);
  padding: 0 14px;
  font-weight: 650;
}

.save-btn {
  width: 260px;
  border: 0;
  background: var(--console-primary);
  color: #fff;
  justify-self: center;
}

.metric-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--console-section-gap);
}

.settings-grid {
  display: grid;
  grid-template-columns: 1.05fr 1fr 1.05fr;
  gap: var(--console-section-gap);
}

.lower-grid {
  display: grid;
  grid-template-columns: 1fr 2fr;
  gap: var(--console-section-gap);
}

.settings-card {
  padding: 20px;
}

label {
  display: grid;
  grid-template-columns: 90px minmax(0, 1fr);
  align-items: center;
  gap: 12px;
  margin-bottom: 12px;
}

label span {
  color: var(--console-text-secondary);
  font-size: 13px;
}

input,
select {
  width: 100%;
  height: 34px;
  border: 1px solid var(--console-border);
  border-radius: 7px;
  background: #fbfaf7;
  color: var(--console-text-primary);
  padding: 0 10px;
}

.setting-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  min-height: 58px;
}

.setting-row + .setting-row {
  border-top: 1px solid var(--console-border);
}

.setting-row strong {
  display: block;
  font-size: 14px;
}

.setting-row p {
  margin: 5px 0 0;
  color: var(--console-text-secondary);
  font-size: 12px;
}

.switch {
  position: relative;
  flex: none;
  width: 34px;
  height: 18px;
  border-radius: 999px;
  background: #d9d2c1;
}

.switch::after {
  content: "";
  position: absolute;
  top: 2px;
  left: 2px;
  width: 14px;
  height: 14px;
  border-radius: 999px;
  background: #fff;
}

.switch.on {
  background: var(--console-primary);
}

.switch.on::after {
  left: 18px;
}

.operation-card header {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.operation-card a {
  color: var(--console-primary);
  font-size: 13px;
  text-decoration: none;
}

table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}

th,
td {
  border-bottom: 1px solid var(--console-border);
  padding: 10px 12px;
  text-align: left;
}

th {
  color: var(--console-text-secondary);
  background: #fbfaf5;
}

@media (max-width: 1360px) {
  .settings-grid,
  .lower-grid {
    grid-template-columns: 1fr;
  }

  .profile-copy dl,
  .metric-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
