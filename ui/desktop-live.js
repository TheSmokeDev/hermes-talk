/* Desktop's GPT-Live lane uses its captured public gateway, not the optional
 * canonical task adapter. Provider credentials remain with the Hermes broker. */
function createDesktopLiveControls({ host, scope, assertOwner, fetchJSON, storage, lifetimeSignal }) {
  const route = '/api/plugins/hermes-talk/desktop/live/session';
  let outboxWrites = Promise.resolve();
  let historyStages = Promise.resolve();
  const bindings = new WeakSet();
  const readText = row => typeof row?.text === 'string' ? row.text
    : typeof row?.content === 'string' ? row.content : '';
  const safeError = error => String(error?.message || 'Hermes request failed')
    .replace(/\bBearer\s+\S+/gi, 'Bearer [redacted]')
    .replace(/\b(?:sk-|ghp_|xox[baprs]-)[A-Za-z0-9_-]+/g, '[redacted]').slice(0, 400);
  const abort = () => new DOMException('Request cancelled', 'AbortError');
  const check = (signal, gateway) => {
    if (signal?.aborted) throw abort();
    const owner = assertOwner();
    if (gateway && host.getGateway?.() !== gateway) throw abort();
    return owner;
  };
  const checkBinding = (signal, binding) => {
    const owner = check(signal, binding?.gateway);
    if (!binding || ['connectionId', 'profile', 'sessionId', 'storedSessionId']
      .some(key => owner[key] !== binding.owner[key])) throw abort();
    return owner;
  };
  const storageBinding = binding => {
    // Local recovery belongs to the captured conversation even after navigation.
    // Network requests still require checkBinding and the host's write fences.
    if (!bindings.has(binding)) throw abort();
  };
  const request = async (method, params, signal, gateway) => {
    check(signal, gateway);
    if (!gateway?.request) throw new Error('Hermes gateway unavailable.');
    const value = await gateway.request(method, { ...params, profile: scope.profile });
    check(signal, gateway);
    return value;
  };
  const protocol = async (signal, gateway) => {
    try {
      const result = await request('session.list', { scope: 'stored', limit: 1 }, signal, gateway);
      if (result?.scope !== 'stored') throw new Error('Unknown Hermes session protocol.');
      return 'canonical';
    } catch (error) {
      if (error?.code === 4000 && /invalid params for session\.list: scope:/.test(error.message)) return 'legacy';
      throw error;
    }
  };
  const snapshot = async (signal, binding) => {
    const owner = checkBinding(signal, binding);
    const result = await request('session.resume', { session_id: owner.storedSessionId,
      ...(binding.protocol === 'legacy' ? { lazy: true, inline_images: false, omit_messages: true } : {}) }, signal, binding.gateway);
    if (![result.session_key, result.stored_session_id, result.session_id].includes(owner.storedSessionId) ||
        result.session_id !== owner.sessionId) {
      throw new Error('The saved voice conversation changed. Reopen Talk in that conversation.');
    }
    return result;
  };
  const controls = {
    canUseDesktopLive(status) {
      return status?.desktopLive?.supported === true && status.voiceMode === 'live' &&
        typeof host?.getGateway === 'function';
    },
    async createLiveSession({ status, voice, signal }) {
      if (!controls.canUseDesktopLive(status)) throw new Error('Desktop GPT-Live is unavailable.');
      const owner = check(signal), gateway = host.getGateway();
      if (!owner.sessionId || !owner.storedSessionId) {
        throw new Error('Send one message in this conversation first, then Connect.');
      }
      const title = await request('session.title', { session_id: owner.sessionId }, signal, gateway);
      if (title?.session_key !== owner.storedSessionId) throw new Error('Voice owner could not be verified.');
      const kind = await protocol(signal, gateway);
      const binding = { gateway, protocol: kind, owner: Object.freeze({ ...owner }), dialogue: null };
      try {
        const supported = await request('session.dialogue.capabilities', { session_id: owner.sessionId }, signal, gateway);
        if (supported?.version === 1 && supported.append === true && supported.fenced_submit === true &&
            typeof supported.session_id === 'string' && supported.session_id &&
            typeof supported.store_id === 'string' && supported.store_id &&
            typeof supported.actor_scope === 'string' && supported.actor_scope &&
            Number.isSafeInteger(supported.conversation_generation) &&
            typeof storage?.get === 'function' && typeof storage?.set === 'function') {
          binding.dialogue = Object.freeze({ ...supported });
          binding.outboxKey = 'live-dialogue:' + JSON.stringify([scope.connectionId, scope.profile,
            supported.session_id, supported.store_id, supported.actor_scope, supported.conversation_generation]);
        }
      } catch (error) {
        if (signal?.aborted) throw error;
        // A missing extension does not pretend to be full transcript support.
        binding.dialogue = null;
      }
      Object.freeze(binding);
      bindings.add(binding);
      // Finish the previous call's durable staging before seeding a new provider
      // session. Unknown delivery must never become a second user input.
      await historyStages;
      if (!await controls.reconcileLiveHistory(binding, signal)) {
        throw new Error('Voice history is still pending. Let the current Hermes task finish, then reconnect.');
      }
      const history = await request('session.history', { session_id: owner.sessionId }, signal, gateway);
      checkBinding(signal, binding);
      if (!Array.isArray(history?.messages)) throw new Error('The selected conversation history is unavailable.');
      let budget = 12000;
      const seed = [];
      for (const row of history.messages.filter(row => ['user', 'assistant'].includes(row.role)).slice(-12).reverse()) {
        const text = readText(row).slice(0, budget);
        if (text) { seed.unshift({ role: row.role, content: text }); budget -= text.length; }
        if (!budget) break;
      }
      const pendingRequests = (await controls.loadLiveOutbox(binding)).filter(row => row.blocked).length;
      return { voiceMode: 'live', engine: 'desktop-live-v1', model: status.desktopLive.model || status.model,
        voice: voice || status.desktopLive.voice || status.voice, live: { transport: 'webrtc' }, history: seed,
        dialogue: binding.dialogue ? { available: true, pendingRequests } : { available: false }, desktopBinding: binding };
    },
    async negotiateLive(sdp, session, signal) {
      checkBinding(signal, session.desktopBinding);
      const result = await fetchJSON(route, { method: 'POST', signal,
        body: JSON.stringify({ sdp, voice: session.voice, history: session.history }) }, 45000);
      checkBinding(signal, session.desktopBinding);
      if (result?.ok !== true || typeof result.sdp !== 'string' || !result.sdp.startsWith('v=0')) {
        throw new Error('GPT-Live did not return a valid audio connection.');
      }
      if (typeof result.providerSessionId !== 'string' || !/^[A-Za-z0-9_-]{1,256}$/.test(result.providerSessionId)) {
        throw new Error('GPT-Live did not identify the audio connection.');
      }
      session.providerSessionId = result.providerSessionId;
      return result.sdp;
    },
    async beginLiveRequest({ id, text, context, signal, binding, onDispatch }) {
      const owner = checkBinding(signal, binding);
      if (typeof text !== 'string' || !text.trim() || text.length > 16000 || !id) {
        throw new Error('A verified spoken or typed request is required.');
      }
      const state = await snapshot(signal, binding);
      if (state.running || state.info?.running || state.queued || state.pending?.length) {
        return { status: 'busy', note: 'This conversation is already working; no new request was sent.' };
      }
      if (binding.dialogue) {
        const current = await request('session.dialogue.capabilities', { session_id: owner.sessionId }, signal, binding.gateway);
        if (['store_id', 'actor_scope', 'session_id', 'conversation_generation']
          .some(key => current?.[key] !== binding.dialogue[key])) {
          throw new Error('The conversation was reset or replaced. Reconnect before sending another voice request.');
        }
      }
      if (!await controls.reconcileLiveHistory(binding, signal)) {
        return { status: 'busy', note: 'Earlier voice history is waiting for the current Hermes task to finish.' };
      }
      let receipt;
      checkBinding(signal, binding);
      onDispatch?.();
      try {
        receipt = await request('prompt.submit', { session_id: owner.sessionId, text,
          surface: 'voice-live', voice_context: String(context || '').slice(-12000), queued: true,
          ...(binding.dialogue?.fenced_submit ? { voice_binding: {
            session_id: binding.dialogue.session_id, store_id: binding.dialogue.store_id,
            actor_scope: binding.dialogue.actor_scope,
            conversation_generation: binding.dialogue.conversation_generation } } : {}),
          ...(binding.protocol === 'canonical' ? { submission_id: 'talk-live-' + id } : {}) }, signal, binding.gateway);
      } catch (error) {
        const reason = error?.data?.reason;
        if (binding.dialogue?.fenced_submit && reason === 'session_busy') {
          return { status: 'busy', note: 'Hermes is still working; this request was not accepted yet.' };
        }
        if (binding.dialogue?.fenced_submit && ['store_mismatch', 'actor_mismatch',
          'stale_conversation', 'stale_attachment', 'permission_denied'].includes(reason)) {
          return { status: 'refused', note: 'The conversation changed. Reconnect before sending another request.' };
        }
        return { status: 'uncertain', note: 'The request may have been accepted. Inspect the chat before retrying.',
          detail: safeError(error) };
      }
      if (binding.protocol === 'canonical' && receipt?.ref?.session_id === owner.sessionId &&
          typeof receipt.admission_id === 'string' && ['queued', 'started', 'terminal'].includes(receipt.status)) {
        return { status: 'accepted', protocol: binding.protocol, binding, admissionId: receipt.admission_id,
          runtimeId: owner.sessionId, storedId: owner.storedSessionId };
      }
      if (binding.protocol === 'legacy' && receipt?.status === 'streaming' && Number.isInteger(receipt.user_row_id)) {
        return { status: 'accepted', protocol: binding.protocol, binding, userRowId: receipt.user_row_id,
          runtimeId: owner.sessionId, storedId: owner.storedSessionId };
      }
      return { status: 'uncertain', note: 'Hermes returned no correlatable turn receipt. Inspect the chat before retrying.' };
    },
    async pollLiveRequest(handle, signal) {
      const binding = handle.binding;
      const owner = checkBinding(signal, binding);
      if (handle.runtimeId !== owner.sessionId || handle.storedId !== owner.storedSessionId) throw abort();
      if (handle.protocol === 'canonical') {
        const receipt = await request('prompt.receipt', { session_id: owner.sessionId,
          admission_id: handle.admissionId, include_result: true }, signal, binding.gateway);
        if (receipt?.admission_id !== handle.admissionId || receipt?.ref?.session_id !== owner.sessionId) {
          throw new Error('Hermes returned a different task receipt.');
        }
        if (receipt.status === 'unknown') return { status: 'uncertain', text: 'Hermes cannot confirm this turn yet.' };
        if (receipt.status !== 'terminal') return { status: 'running' };
        return { status: receipt.outcome === 'completed' ? 'done' : 'failed',
          text: typeof receipt.result?.final_response === 'string' ? receipt.result.final_response.slice(0, 12000)
            : 'The Hermes turn ended without a returned answer.' };
      }
      const state = await snapshot(signal, binding);
      if (state.running || state.info?.running) return { status: 'running',
        waiting: Boolean(state.pending_approval || state.pending_clarify) };
      const history = await request('session.history', { session_id: owner.sessionId }, signal, binding.gateway);
      const messages = Array.isArray(history?.messages) ? history.messages : [];
      const at = messages.findIndex(row => row.role === 'user' && row.row_id === handle.userRowId);
      if (at < 0) return { status: 'uncertain', text: 'The original request row is unavailable.' };
      const tail = messages.slice(at + 1).filter(row => !row.display_metadata?.external_dialogue);
      if (tail.some(row => row.role === 'user')) return { status: 'uncertain', text: 'Another turn followed this request; inspect the chat for its exact result.' };
      const last = tail.filter(row => row.role === 'assistant' && readText(row).trim() &&
        !row.display_metadata?.external_dialogue).at(-1);
      if (!last) return { status: 'uncertain', text: 'Hermes ended the turn without a saved answer.' };
      return { status: last.display_kind === 'failed_turn' ? 'failed' : 'done', text: readText(last).slice(0, 12000) };
    },
    async appendLiveDialogue(batch, signal, binding) {
      const owner = checkBinding(signal, binding);
      if (!binding?.dialogue) return { status: 'unsupported' };
      if (owner.storedSessionId !== binding.owner.storedSessionId) throw abort();
      try {
        const result = await request('session.dialogue.append', { session_id: owner.sessionId,
          event_id: batch.event_id, source_session_id: batch.source_session_id,
          store_id: binding.dialogue.store_id, actor_scope: binding.dialogue.actor_scope,
          conversation_generation: binding.dialogue.conversation_generation,
          messages: batch.messages }, signal, binding.gateway);
        if (!['saved', 'already_saved'].includes(result?.status) || result.event_id !== batch.event_id ||
            result.source_session_id !== batch.source_session_id || result.store_id !== binding.dialogue.store_id ||
            result.actor_scope !== binding.dialogue.actor_scope ||
            result.conversation_generation !== binding.dialogue.conversation_generation ||
            result.session_id !== binding.dialogue.session_id || !Array.isArray(result.message_ids) ||
            result.message_ids.length !== batch.messages.length) {
          return { status: 'uncertain', detail: 'The transcript receipt did not match this conversation.' };
        }
        return result;
      } catch (error) {
        if (signal?.aborted) throw error;
        const reason = error?.data?.reason || '';
        if (reason === 'session_busy') return { status: 'busy' };
        return { status: 'uncertain', detail: safeError(error) };
      }
    },
    async loadLiveOutbox(binding, wait = true) {
      if (wait) await outboxWrites;
      storageBinding(binding);
      if (!binding?.dialogue) return [];
      const value = await storage.get(binding.outboxKey, []);
      const outbox = value == null ? [] : value;
      if (!Array.isArray(outbox) || outbox.length > 256 || JSON.stringify(outbox).length > 1_000_000 ||
          outbox.some(row => typeof row?.event_id !== 'string' || !row.event_id ||
            typeof row.source_session_id !== 'string' || !row.source_session_id ||
            !Array.isArray(row.messages) || row.messages.length < 1 || row.messages.length > 2 ||
            row.messages.some(message => !['user', 'assistant'].includes(message.role) ||
              typeof message.content !== 'string' || message.content.length > 16000))) {
        throw new Error('Pending voice history could not be read safely. It has not been discarded.');
      }
      return outbox;
    },
    async reconcileLiveHistory(binding, signal) {
      for (const batch of await controls.loadLiveOutbox(binding)) {
        // Retain uncertain submitted input for inspection. Reconnection never
        // executes it again or guesses whether a second transcript row is safe.
        if (batch.blocked) continue;
        const receipt = await controls.appendLiveDialogue(batch, signal, binding);
        if (receipt.status === 'busy') return false;
        if (!['saved', 'already_saved'].includes(receipt.status)) {
          throw new Error('Voice history is pending because its saved receipt could not be verified.');
        }
        await controls.updateLiveOutbox(binding, [], batch.event_id);
      }
      return true;
    },
    async updateLiveOutbox(binding, additions = [], acknowledged = null) {
      const operation = outboxWrites.then(async () => {
        storageBinding(binding);
        if (!binding?.dialogue) throw new Error('This host does not support saving spoken history.');
        const current = await controls.loadLiveOutbox(binding, false);
        const outbox = current.filter(row => row.event_id !== acknowledged);
        for (const row of additions) {
          const existing = outbox.find(item => item.event_id === row.event_id);
          if (existing && JSON.stringify(existing) !== JSON.stringify(row)) throw new Error('Conflicting pending transcript event.');
          if (!existing) outbox.push(row);
        }
        if (outbox.length > 256 || JSON.stringify(outbox).length > 1_000_000) {
          throw new Error('Pending voice history is full. It has not been discarded.');
        }
        await storage.set(binding.outboxKey, outbox);
        return outbox;
      });
      outboxWrites = operation.catch(() => {});
      return operation;
    },
    historySignal() { return lifetimeSignal?.(); },
    trackLiveHistory(promise) { historyStages = Promise.all([historyStages, promise]); },
    createLiveTransport(BaseTransport, session, callbacks) {
      const Transport = createDesktopLiveTransport(BaseTransport, controls);
      return new Transport(session, callbacks);
    },
  };
  return controls;
}

function createDesktopLiveTransport(BaseTransport, controls) {
  const chunkText = text => {
    const chunks = []; let chunk = '', size = 0;
    for (const char of String(text || '').slice(0, 12000)) {
      const width = new TextEncoder().encode(char).length;
      if (size + width > 500) { chunks.push(chunk); chunk = ''; size = 0; }
      chunk += char; size += width;
    }
    if (chunk) chunks.push(chunk);
    return chunks;
  };
  return class DesktopLiveTransport extends BaseTransport {
    constructor(session, callbacks) {
      super(session, callbacks);
      this.live = true;
      this.desktopLive = true;
      this.liveAbort = new AbortController();
      this.ready = new Promise((resolve, reject) => { this.readyResolve = resolve; this.readyReject = reject; });
      // A startup error can arrive before start() reaches its readiness await.
      this.ready.catch(() => {});
      this.turns = new Map();
      this.delegations = new Map();
      this.pendingDelegations = [];
      this.activeWork = false;
      this.timers = new Set();
      this.sourceSession = null;
      this.dialogueOutbox = [];
      this.dialogueSaving = false;
      this.dialogueStage = Promise.resolve();
    }
    later(fn, milliseconds) {
      const timer = window.setTimeout(() => { this.timers.delete(timer); if (!this.closed) fn(); }, milliseconds);
      this.timers.add(timer); return timer;
    }
    async start() {
      const timeout = this.later(() => this.readyReject(new Error('GPT-Live did not become ready.')), 30000);
      try {
        this.dialogueOutbox = await controls.loadLiveOutbox(this.session.desktopBinding);
        await super.start();
        await this.ready;
        if (this.closed) throw new Error('GPT-Live connection closed during startup.');
        this.channel.addEventListener('close', () => { if (!this.closed) this.fail('GPT-Live connection closed.'); });
        this.cb.onStatus(this.session.dialogue?.pendingRequests
          ? 'Listening… An earlier request has unconfirmed delivery. Check the chat before repeating it.'
          : this.session.dialogue?.available ? 'Listening…' : 'Listening… Voice-only dialogue is not saved on this host.');
        void this.flushDialogue();
      } catch (error) { this.stop(); throw error; }
      finally { window.clearTimeout(timeout); this.timers.delete(timeout); }
    }
    async postOffer(offer) {
      return controls.negotiateLive(offer.sdp, this.session, this.liveAbort.signal);
    }
    contextText() {
      return [...this.turns.values()].slice(-12).map(row => row.role + ': ' + row.text).join('\n').slice(-12000);
    }
    appendResult(id, text, thinking = false) {
      for (const chunk of chunkText(text)) {
        this.send(id ? { type: 'delegation.context.append', delegation_item_id: id,
          channel: thinking ? 'commentary' : 'speakable', content: [{ type: 'input_text', text: chunk }] }
          : { type: thinking ? 'session.thinking.append' : 'session.commentary.append',
            delegation_id: null, content: chunk });
      }
    }
    handleEvent(raw) {
      if (this.closed) return;
      let event; try { event = JSON.parse(String(raw)); } catch (_) { return; }
      if (event.type === 'session.started') {
        const id = event.session?.id || this.session.providerSessionId;
        if (typeof id !== 'string' || !/^[A-Za-z0-9_-]{1,256}$/.test(id) ||
          (event.session?.id && this.session.providerSessionId && id !== this.session.providerSessionId)) {
          this.fail('GPT-Live did not identify the connected session.'); return;
        }
        this.sourceSession = id;
        this.readyResolve(); return;
      }
      if (event.type === 'error') {
        const error = new Error('GPT-Live rejected a session command.');
        this.readyReject(error);
        this.cb.onError(error.message);
        return;
      }
      if (event.type === 'session.closed') { this.fail('GPT-Live session ended. Reconnect when ready.'); return; }
      if (event.type === 'turn.delta') {
        const row = this.turns.get(event.turn_id);
        if (!row || row.final || typeof event.delta !== 'string' || row.text.length + event.delta.length > 16000) return;
        row.text += event.delta;
        row.end_ms = event.end_ms;
        this.cb.onTranscript(row.role, row.text, false, { item_id: row.id, finality: 'item' });
        return;
      }
      if (['turn.created', 'turn.done'].includes(event.type)) {
        const item = event.turn;
        const role = item?.role, text = item?.transcript;
        if (typeof item?.id !== 'string' || !item.id || item.id.length > 256 ||
            !['user', 'assistant'].includes(role) || typeof text !== 'string') return;
        if (text.length > 16000 || !this.turns.has(item.id) && this.turns.size >= 128) {
          this.fail('This voice call reached its transcript limit. Reconnect to continue.'); return;
        }
        const row = this.turns.get(item.id) || { id: item.id, role, delegated: false };
        if (row.role !== role || row.final && row.text !== text) { this.fail('GPT-Live returned conflicting transcript identities.'); return; }
        if (event.type === 'turn.created' && role === 'user') this.stageDialogue(false);
        row.text = text; row.final = row.final || event.type === 'turn.done';
        row.start_ms = item.start_ms; row.end_ms = item.end_ms;
        this.turns.set(item.id, row);
        this.cb.onTranscript(role, text, Boolean(row.final), { event_id: event.event_id,
          item_id: item.id, finality: row.final ? 'turn' : 'item' });
        if (row.final) this.stageDialogue(false);
        void this.drainDelegations();
        return;
      }
      if (event.type === 'delegation.created' || event.type === 'session.delegation.created') {
        const item = event.type === 'delegation.created' ? event.item : event.delegation;
        if (typeof item?.id !== 'string' || !item.id || item.id.length > 256 ||
            item.type !== 'delegation' || item.target !== 'client' || this.delegations.has(item.id)) return;
        if (this.delegations.size >= 128) { this.fail('Reconnect before starting more Live requests.'); return; }
        // The subscription protocol names the exact spoken input. Generated
        // delegation content and "most recent user" guesses cannot replace it.
        const user = this.turns.get(item.user_bidi_turn_id);
        if (!user || user.role !== 'user' || user.staged || user.staging || user.delegated || user.persistedByTask) {
          this.appendResult(item.id, 'This request could not be linked to an unsent spoken turn. Please repeat it.'); return;
        }
        user.delegated = true;
        const work = { id: item.id, user, accepted: false };
        this.delegations.set(item.id, work); this.pendingDelegations.push(work);
        void this.drainDelegations();
      }
    }
    stageDialogue(includeTail) {
      if (!this.session.dialogue?.available || !this.sourceSession) return;
      const rows = [...this.turns.values()];
      const batches = [], stagedRows = [];
      const stage = (messages, selected, blocked = false) => {
        selected.forEach(row => { row.staging = true; stagedRows.push(row); });
        batches.push({ event_id: window.crypto.randomUUID(), source_session_id: this.sourceSession,
          messages, ...(blocked ? { blocked: 'origin_uncertain' } : {}) });
      };
      for (let i = 0; i < rows.length; i++) {
        const row = rows[i];
        if (!row.final || row.staged || row.staging || !row.text.trim()) continue;
        if (row.role === 'user') {
          const work = [...this.delegations.values()].find(item => item.user === row);
          if (row.persistedByTask) { row.staged = true; continue; }
          if (row.delegated && !includeTail) continue;
          if (work?.uncertain || work?.dispatching) {
            stage([{ role: 'user', content: row.text }], [row], true);
            continue;
          }
          const assistant = rows[i + 1];
          if (!assistant || assistant.role !== 'assistant' || !assistant.final || assistant.staged || assistant.staging) {
            if (includeTail || assistant?.role === 'user') stage([{ role: 'user', content: row.text }], [row]);
            continue;
          }
          stage([{ role: 'user', content: row.text }, { role: 'assistant', content: assistant.text }], [row, assistant]);
        } else {
          // Spoken paraphrases have their own external-voice provenance; do
          // not replace the canonical Hermes answer or duplicate its user row.
          const previousUser = rows.slice(0, i).reverse().find(item => item.role === 'user');
          if (previousUser && !previousUser.staged && !previousUser.staging && !previousUser.persistedByTask) continue;
          stage([{ role: 'assistant', content: row.text }], [row]);
        }
      }
      if (!batches.length) return;
      this.dialogueStage = this.dialogueStage.then(async () => {
        this.dialogueOutbox = await controls.updateLiveOutbox(this.session.desktopBinding, batches);
        stagedRows.forEach(row => { row.staging = false; row.staged = true; });
        // Durable staging must not wait behind a stalled network append.
        void this.flushDialogue();
      }).catch(() => {
        stagedRows.forEach(row => { row.staging = false; });
        this.cb.onError('Spoken history could not be saved. Pending dialogue has not been confirmed.');
      });
      controls.trackLiveHistory(this.dialogueStage);
    }
    async flushDialogue() {
      if (this.dialogueSaving || !this.dialogueOutbox.length) return;
      this.dialogueSaving = true;
      try {
        this.dialogueOutbox = await controls.loadLiveOutbox(this.session.desktopBinding);
        for (const batch of this.dialogueOutbox) {
          if (batch.blocked) {
            this.cb.onError('A voice request has unconfirmed task delivery. Its transcript is retained for inspection, not copied again.');
            continue;
          }
          const receipt = await controls.appendLiveDialogue(batch, controls.historySignal(), this.session.desktopBinding);
          if (receipt.status === 'busy') {
            if (!this.closed) this.later(() => { void this.flushDialogue(); }, 1500);
            return;
          }
          if (!['saved', 'already_saved'].includes(receipt.status)) {
            this.cb.onError('Voice history remains pending. Its original receipt will be reconciled on reconnect.');
            return;
          }
          this.dialogueOutbox = await controls.updateLiveOutbox(this.session.desktopBinding, [], batch.event_id);
        }
      } catch (_) { this.cb.onError('Voice history remains pending for this conversation.'); }
      finally { this.dialogueSaving = false; }
    }
    async drainDelegations() {
      if (this.closed || this.activeWork || !this.pendingDelegations.length) return;
      const work = this.pendingDelegations[0];
      if (!work.user.final) return;
      this.pendingDelegations.shift();
      this.activeWork = true;
      try {
        await this.dialogueStage;
        if (this.closed) return;
        const handle = await controls.beginLiveRequest({ id: work.id, text: work.user.text,
          context: this.contextText(), signal: this.liveAbort.signal, binding: this.session.desktopBinding,
          onDispatch: () => { work.dispatching = true; } });
        work.dispatching = false;
        if (this.closed) return;
        if (handle.status === 'busy') {
          this.pendingDelegations.unshift(work);
          this.appendResult(work.id, handle.note, true);
          this.later(() => { void this.drainDelegations(); }, 1500);
          return;
        }
        if (handle.status !== 'accepted') {
          work.uncertain = handle.status === 'uncertain';
          this.appendResult(work.id, handle.note || 'Delivery unconfirmed. Inspect the chat.'); return;
        }
        work.accepted = true;
        work.user.persistedByTask = true;
        this.stageDialogue(false);
        this.cb.onStatus('Hermes is working in this conversation.');
        await this.watchWork(handle, work.id);
      } catch (error) { if (!this.closed) this.appendResult(work.id, 'The request could not be confirmed. Inspect the chat before retrying.'); }
      finally {
        this.activeWork = false;
        if (!this.closed && this.pendingDelegations[0] !== work) void this.drainDelegations();
      }
    }
    async watchWork(handle, id) {
      const until = Date.now() + 30 * 60 * 1000;
      while (!this.closed && Date.now() < until) {
        const result = await controls.pollLiveRequest(handle, this.liveAbort.signal);
        if (this.closed) return;
        if (result.status !== 'running') {
          this.appendResult(id, result.text || 'Hermes finished this turn.');
          this.cb.onStatus(result.status === 'done' ? 'Listening…' : 'Inspect the conversation for the task result.');
          return;
        }
        await new Promise(resolve => { this.waitResolve = resolve; this.later(resolve, 1000); });
        this.waitResolve = null;
      }
    }
    async sendTyped(text) {
      if (this.closed || this.activeWork || this.pendingDelegations.length || typeof text !== 'string' || !text.trim()) return false;
      this.activeWork = true;
      const id = 'typed-' + window.crypto.randomUUID().replace(/-/g, '');
      try {
        await this.dialogueStage;
        if (this.closed) return false;
        const handle = await controls.beginLiveRequest({ id, text, context: this.contextText(), signal: this.liveAbort.signal,
          binding: this.session.desktopBinding });
        if (handle.status !== 'accepted') throw new Error(handle.note || 'Input delivery is unconfirmed.');
        this.cb.onTranscript('user', text, true);
        void this.watchWork(handle, null).catch(() => {
          if (!this.closed) this.cb.onError('Task result unavailable. Inspect the saved conversation.');
        }).finally(() => { this.activeWork = false; void this.drainDelegations(); });
        return true;
      } catch (error) { this.activeWork = false; throw error; }
    }
    fail(message) { this.readyReject(new Error(message)); this.cb.onError(message); this.stop(); }
    stop(beforeTaskClose) {
      if (this.closed) return;
      this.stageDialogue(true);
      this.send({ type: 'session.close' });
      this.liveAbort.abort();
      for (const timer of this.timers) window.clearTimeout(timer);
      this.timers.clear(); this.waitResolve?.();
      this.readyReject(new Error('GPT-Live connection stopped.'));
      super.stop(beforeTaskClose);
      this.cb.onClosed?.();
    }
  };
}
