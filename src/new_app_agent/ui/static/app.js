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
    newAnthropicKey: '',
    newHmac: '',
    personaCreds: {},
    diagnostics: null,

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
      this.personaCreds = {};
      for (const ps of this.currentApp.personas_seed) {
        this.personaCreds[ps.id] = { email: '', password: '' };
      }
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

    async runDiagnostics() {
      const r = await fetch('/api/health');
      this.diagnostics = await r.json();
    },

    async saveAnthropicKey() {
      if (!this.newAnthropicKey.trim()) return;
      await fetch('/api/settings/anthropic-key', {
        method: 'PUT', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({value: this.newAnthropicKey}),
      });
      this.newAnthropicKey = '';
      await this.loadSettings();
    },

    async clearAnthropicKey() {
      await fetch('/api/settings/anthropic-key', {method: 'DELETE'});
      await this.loadSettings();
    },

    async updateApp() {
      const allowed = ['name', 'url', 'brief_path', 'auth_provider', 'auth_config', 'personas_seed'];
      const body = {};
      for (const k of allowed) body[k] = this.currentApp[k];
      await fetch(`/api/apps/${this.currentApp.id}`, {
        method: 'PUT', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(body),
      });
      await this.loadApps();
      this.route = 'app-detail';
    },

    async setHmac() {
      if (!this.newHmac.trim()) return;
      await fetch(`/api/apps/${this.currentApp.id}/secrets/hmac`, {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({value: this.newHmac}),
      });
      this.newHmac = '';
      await this.openApp(this.currentApp.id);  // refresh status
      this.route = 'edit-app';
    },

    async clearHmac() {
      await fetch(`/api/apps/${this.currentApp.id}/secrets/hmac`, {method: 'DELETE'});
      await this.openApp(this.currentApp.id);
      this.route = 'edit-app';
    },

    async setPersonaCreds(personaId) {
      const c = this.personaCreds[personaId];
      if (!c?.email || !c?.password) return;
      await fetch(`/api/apps/${this.currentApp.id}/secrets/persona`, {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({
          persona_id: personaId, provider: this.currentApp.auth_provider,
          email: c.email, password: c.password,
        }),
      });
      c.email = ''; c.password = '';
    },
  };
}
