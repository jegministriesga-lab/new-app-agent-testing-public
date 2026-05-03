function app() {
  return {
    route: 'dashboard',
    apps: [],
    runs: [],
    allRuns: [],
    currentApp: null,
    hmacSetForCurrent: false,
    newApp: { id: '', name: '', url: '', brief_path: '', auth_provider: 'pco', auth_config: {} },
    runHistoryByApp: {},
    settings: null,
    activeRunId: null,
    activeStream: null,
    savedPlans: [],
    planPhase: '',
    personaCredsStatus: {},
    newAnthropicKey: '',
    newHmac: '',
    personaCreds: {},
    diagnostics: null,

    init() {
      this.$watch('activeRunId', (id) => {
        if (id) this.streamRun(id);
      });
      // Carry on with the original init.
      this.loadApps().then(async () => {
        await this.loadSettings();
        for (const a of this.apps) {
          const r = await fetch(`/api/runs?app_id=${encodeURIComponent(a.id)}`);
          this.runHistoryByApp[a.id] = await r.json();
        }
      });
    },

    async loadApps() {
      const r = await fetch('/api/apps');
      this.apps = await r.json();
    },

    async loadSettings() {
      const r = await fetch('/api/settings');
      this.settings = await r.json();
    },

    async loadAllRuns() {
      const r = await fetch('/api/runs');
      this.allRuns = await r.json();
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
      this.personaCredsStatus = status.personas || {};
      const runs = await fetch(`/api/runs?app_id=${id}`);
      this.runs = (await runs.json()).slice(0, 20);
      const sp = await fetch(`/api/apps/${id}/saved-plans`);
      this.savedPlans = sp.ok ? await sp.json() : [];
      this.personaCreds = {};
      for (const ps of this.currentApp.personas_seed) {
        this.personaCreds[ps.id] = { email: '', password: '' };
      }
      this.route = 'app-detail';
    },

    removePlanPersona(i) {
      const p = this.currentPlan.personas[i];
      const refs = this.currentPlan.scenarios.filter(s => s.persona === p.id).length;
      const msg = refs > 0
        ? `Remove persona "${p.id}"? This will also delete ${refs} scenario(s) assigned to them.`
        : `Remove persona "${p.id}"?`;
      if (!confirm(msg)) return;
      this.currentPlan.scenarios = this.currentPlan.scenarios.filter(s => s.persona !== p.id);
      this.currentPlan.personas.splice(i, 1);
    },

    async deleteSavedPlan(planRunId) {
      if (!confirm('Delete this saved plan? This removes the plan.yaml from disk.')) return;
      const r = await fetch(`/api/apps/${this.currentApp.id}/saved-plans/${planRunId}`, {method: 'DELETE'});
      if (!r.ok) { alert(`Delete failed: ${await r.text()}`); return; }
      const sp = await fetch(`/api/apps/${this.currentApp.id}/saved-plans`);
      this.savedPlans = await sp.json();
    },

    async editSavedPlan(planRunId) {
      this.planRunId = planRunId;
      this.planLoading = false;
      this.planPhase = '';
      this.currentPlan = null;
      this.route = 'plan-editor';
      await this.loadPlanYaml(planRunId);
    },

    async duplicateSavedPlan(planRunId) {
      const r = await fetch(`/api/apps/${this.currentApp.id}/saved-plans/${planRunId}/duplicate`, {method: 'POST'});
      if (!r.ok) { alert(`Duplicate failed: ${await r.text()}`); return; }
      const { run_id } = await r.json();
      const sp = await fetch(`/api/apps/${this.currentApp.id}/saved-plans`);
      this.savedPlans = await sp.json();
      // Open the new copy in the editor so the user can immediately trim it.
      this.editSavedPlan(run_id);
    },

    async executeSavedPlan(planRunId) {
      const r = await fetch(`/api/apps/${this.currentApp.id}/execute`, {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({plan_run_id: planRunId}),
      });
      if (!r.ok) { alert(`Execute failed: ${await r.text()}`); return; }
      const { run_id } = await r.json();
      this.activeRunId = run_id;
      this.route = 'live-run';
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

    planRunId: null,
    planLoading: false,
    currentPlan: null,

    async startPlan(appId) {
      this.route = 'plan-editor';
      this.planLoading = true;
      this.planPhase = '';
      this.currentPlan = null;
      const r = await fetch(`/api/apps/${appId}/plan`, {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({}),
      });
      if (!r.ok) {
        alert(`Plan failed to start: ${await r.text()}`);
        this.planLoading = false; this.route = 'app-detail';
        return;
      }
      const { run_id } = await r.json();
      this.planRunId = run_id;
      // Wait via SSE for the DoneEvent, then GET the plan YAML.
      try {
        await this.waitForPlanComplete(run_id);
      } catch (e) {
        alert(`Plan failed: ${e.message}`);
        this.planLoading = false; this.route = 'app-detail';
        return;
      }
      await this.loadPlanYaml(run_id);
      this.planLoading = false;
    },

    waitForPlanComplete(runId) {
      return new Promise((resolve, reject) => {
        const es = new EventSource(`/api/runs/${runId}/stream`);
        es.addEventListener('phase', (e) => {
          try {
            const d = JSON.parse(e.data);
            this.planPhase = d.message ? `${d.phase}: ${d.message}` : d.phase;
          } catch (_) {}
        });
        es.addEventListener('done', (e) => {
          try {
            const d = JSON.parse(e.data);
            if (d.status === 'failed') { es.close(); reject(new Error('planner failed — see server logs')); return; }
          } catch (_) {}
          es.close(); resolve();
        });
        es.addEventListener('error', (e) => {
          if (e.data) {
            let msg = '';
            try { msg = JSON.parse(e.data).message || ''; } catch (_) { msg = e.data; }
            es.close(); reject(new Error(msg || 'plan stream errored'));
          }
        });
      });
    },

    async loadPlanYaml(runId) {
      // The runner saves plan.yaml in the run dir. We expose a separate
      // endpoint for the structured plan in Task 15; for now fetch and
      // YAML-parse on the client via a shim. Simplest: call a helper
      // endpoint we add.
      const r = await fetch(`/api/runs/${runId}/plan.json`);
      this.currentPlan = await r.json();
    },

    async savePlan(execute) {
      // Convert client-edited plan back to YAML on the server.
      await fetch(`/api/apps/${this.currentApp.id}/plan/${this.planRunId}/structured`, {
        method: 'PUT', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(this.currentPlan),
      });
      if (execute) {
        const r = await fetch(`/api/apps/${this.currentApp.id}/execute`, {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({plan_run_id: this.planRunId}),
        });
        if (!r.ok) { alert(await r.text()); return; }
        const { run_id } = await r.json();
        this.activeRunId = run_id;
        this.route = 'live-run';
      } else {
        this.route = 'app-detail';
      }
    },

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
      const allowed = ['name', 'url', 'brief_path', 'auth_provider', 'auth_config', 'personas_seed', 'test_mode_path_prefix'];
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
      if (!c?.email || !c?.password) {
        alert(`Enter both email and password for ${personaId} before saving.`);
        return;
      }
      const r = await fetch(`/api/apps/${this.currentApp.id}/secrets/persona`, {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({
          persona_id: personaId, provider: this.currentApp.auth_provider,
          email: c.email, password: c.password,
        }),
      });
      if (!r.ok) {
        alert(`Save creds failed (${r.status}): ${await r.text()}`);
        return;
      }
      c.email = ''; c.password = '';
      // Refresh status indicators without leaving the edit form.
      const s = await fetch(`/api/apps/${this.currentApp.id}/secrets/status`);
      this.personaCredsStatus = (await s.json()).personas || {};
    },

    timeline: [],
    runDone: false,
    finalStatus: '',
    finalCounts: { critical: 0, high: 0, medium: 0, low: 0 },

    streamRun(runId) {
      this.timeline = [];
      this.runDone = false;
      this.finalStatus = '';
      const es = new EventSource(`/api/runs/${runId}/stream`);
      es.addEventListener('phase', (e) => {
        const d = JSON.parse(e.data);
        this.timeline.push({ key: `phase-${this.timeline.length}`,
          label: d.phase, detail: d.message, status: 'running' });
      });
      es.addEventListener('scenario_start', (e) => {
        const d = JSON.parse(e.data);
        this.timeline.push({ key: d.scenario_id,
          label: d.title, detail: 'running...', status: 'running' });
      });
      es.addEventListener('tool_call', (e) => {
        const d = JSON.parse(e.data);
        const entry = this.timeline.find((t) => t.key === d.scenario_id);
        if (entry) entry.detail = `${d.tool}(${JSON.stringify(d.args).slice(0, 60)})`;
      });
      es.addEventListener('scenario_end', (e) => {
        const d = JSON.parse(e.data);
        const entry = this.timeline.find((t) => t.key === d.scenario_id);
        if (entry) {
          entry.status = d.status;
          entry.detail = d.summary;
        }
      });
      es.addEventListener('cleanup', (e) => {
        const d = JSON.parse(e.data);
        this.timeline.push({ key: 'cleanup',
          label: 'Cleanup', detail: d.success ? 'OK' : `FAILED: ${d.error}`,
          status: d.success ? 'pass' : 'fail' });
      });
      es.addEventListener('done', (e) => {
        const d = JSON.parse(e.data);
        this.runDone = true;
        this.finalStatus = d.status;
        this.finalCounts = d.severity_counts;
        es.close();
      });
      es.addEventListener('error', (e) => {
        // Two cases land here: a server-sent 'error' event with an ErrorEvent
        // payload, and the browser's EventSource transport-level error (no
        // .data) which fires on connection drop or stream end.
        if (e.data) {
          let msg = '';
          try { msg = JSON.parse(e.data).message || ''; } catch (_) { msg = e.data; }
          this.timeline.push({
            key: `error-${this.timeline.length}`,
            label: 'Error', detail: msg, status: 'fail',
          });
          this.runDone = true;
          this.finalStatus = 'failed';
          es.close();
        }
      });
    },

    async cancelRun() {
      if (!this.activeRunId) return;
      await fetch(`/api/runs/${this.activeRunId}/cancel`, {method: 'POST'});
    },
  };
}
