function app() {
  return {
    route: 'dashboard',
    apps: [],
    runs: [],
    currentApp: null,
    hmacSetForCurrent: false,
    newApp: { id: '', name: '', url: '', brief_path: '', auth_provider: 'pco', auth_config: {} },
    runHistoryByApp: {},
    settings: null,
    activeRunId: null,
    activeStream: null,

    async init() {
      await this.loadApps();
      await this.loadSettings();
      // Pre-load run history for severity badges on tiles.
      for (const a of this.apps) {
        const r = await fetch(`/api/runs?app_id=${encodeURIComponent(a.id)}`);
        this.runHistoryByApp[a.id] = await r.json();
      }
    },

    async loadApps() {
      const r = await fetch('/api/apps');
      this.apps = await r.json();
    },

    async loadSettings() {
      const r = await fetch('/api/settings');
      this.settings = await r.json();
    },

    lastRunSummary(appId) {
      const runs = this.runHistoryByApp[appId] || [];
      if (runs.length === 0) return 'Never tested';
      const r = runs[0];
      const c = r.severity_counts || {};
      if (r.status !== 'completed') return r.status;
      if ((c.critical || 0) + (c.high || 0) + (c.medium || 0) + (c.low || 0) === 0) return '✓ All passed';
      return `🔴 ${c.critical} ⚠ ${c.high} ${c.medium}M ${c.low}L`;
    },

    get canPlan() {
      return this.settings && this.settings.anthropic_api_key_set;
    },
    get canExecute() {
      return this.canPlan && this.hmacSetForCurrent;
    },

    async openApp(id) {
      const r = await fetch(`/api/apps/${id}`);
      this.currentApp = await r.json();
      const s = await fetch(`/api/apps/${id}/secrets/status`);
      const status = await s.json();
      this.hmacSetForCurrent = status.hmac;
      const runs = await fetch(`/api/runs?app_id=${id}`);
      this.runs = (await runs.json()).slice(0, 20);
      this.route = 'app-detail';
    },

    async createApp() {
      const payload = { ...this.newApp, personas_seed: [], created_at: new Date().toISOString() };
      const r = await fetch('/api/apps', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      if (!r.ok) { alert(`Create failed: ${await r.text()}`); return; }
      this.newApp = { id: '', name: '', url: '', brief_path: '', auth_provider: 'pco', auth_config: {} };
      await this.loadApps();
      this.route = 'dashboard';
    },

    async deleteApp(id) {
      if (!confirm(`Delete app ${id}? This removes its secrets too.`)) return;
      await fetch(`/api/apps/${id}`, { method: 'DELETE' });
      await this.loadApps();
      this.route = 'dashboard';
    },

    async startPlan(appId) { /* implemented in Task 14 */ },
  };
}
