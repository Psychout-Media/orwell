// static/js/chatSubmitGate.js
/**
 * #1414 (R3 PR12) / ORW-761 slice 4 - the pre-submit GATE of handleChatSubmit, moved out of chat.js with NO logic change.
 * Each function is one early-return branch of the send handler: it does the branch's work and returns true when it handled the send (the caller then returns), false to fall through.
 * The state they read (`_pendingRegenAttachments`, the release-flag closure) is passed in, so this module holds no turn state. Imported only from chat.js (#1399 single-eval).
 */
import uiModule from './ui.js';
import sessionModule from './sessions.js';
import fileHandlerModule from './fileHandler.js';
import slashCommands, { isCommand, handleSetupInput, handleSetupWizard } from './slashCommands.js';
import { chatState } from './chatState.js';
import { _enqueueSend, _flushSendOutbox, _outboxHasBlockingSendFor, _outboxOnline, _armOutboxRetry } from './chatOutbox.js';

/** #985 P2-A: SEND-WHILE-STREAMING queues instead of stopping. True when the composer text was queued. */
export function _queueIfStreaming(_headless) {
  if (chatState.isStreaming && !_headless) {
    const _qInput = uiModule.el('message');
    const _qText = _qInput ? (_qInput.value || '') : '';
    const _qTrim = _qText.trim();
    if (_qTrim && !isCommand(_qTrim) && slashCommands.getSetupMode && !slashCommands.getSetupMode()) {
      _enqueueSend(_qText);
      return true;
    }
    // empty composer / slash / setup mode → fall through to the existing Stop semantics
  }
  return false;
}

/** #891: a fresh composer send joins the outbox queue behind older undispatched sends for the same session. True when it joined. */
export function _joinOutboxFifo(_headless, pendingRegenAttachments) {
  if (!chatState.isStreaming && !_headless) {
    const _fifoInput = uiModule.el('message');
    const _fifoText = _fifoInput ? (_fifoInput.value || '') : '';
    const _fifoTrim = _fifoText.trim();
    if (_fifoTrim && !isCommand(_fifoTrim) &&
        slashCommands.getSetupMode && !slashCommands.getSetupMode() &&
        !fileHandlerModule.getPendingCount() &&
        !(pendingRegenAttachments && pendingRegenAttachments.length) &&
        _outboxHasBlockingSendFor(sessionModule.getCurrentSessionId())) {
      _enqueueSend(_fifoText);
      _armOutboxRetry();
      // Nudge the drain: the restore's own kick may already have run and parked on backoff.
      try { setTimeout(() => { try { _flushSendOutbox(); } catch (_) {} }, 0); } catch (_) {}
      return true;
    }
  }
  return false;
}

/** Setup mode intercepts the next message (slash commands pass through). True when the message was consumed as setup input. */
export function _interceptSetupMode(_headless, _releaseSendFlag) {
  // --- Setup mode: intercept next message (but let slash commands through) ---
  if (!_headless) {
    const el = uiModule.el;
    const rawMsg = (el('message').value || '').trim();
    const currentSetupMode = slashCommands.getSetupMode();
    if (currentSetupMode && rawMsg && !isCommand(rawMsg)) {
      const mode = currentSetupMode;
      slashCommands.clearSetupMode(mode === 'endpoint-provider' || mode === 'endpoint-key-for-provider');
      el('message').value = '';
      if (window._syncModelPickerAutohide) window._syncModelPickerAutohide();
      if (uiModule.autoResize) uiModule.autoResize(el('message'));
      if (mode === true || mode === 'endpoint') {
        handleSetupInput(rawMsg);
      } else {
        handleSetupWizard(mode, rawMsg);
      }
      _releaseSendFlag();
      return true;
    }
    if (currentSetupMode && rawMsg && isCommand(rawMsg)) {
      slashCommands.clearSetupMode();  // Clear setup mode, fall through to slash handler
    }
  }
  return false;
}

/** #891 P0-2: an OFFLINE send goes straight to the durable outbox. True when it was enqueued. */
export function _enqueueIfOffline(_headless, msg, pendingRegenAttachments, _releaseSendFlag) {
  if (!_headless && !_outboxOnline() && msg.trim() && !isCommand(msg.trim()) &&
      !fileHandlerModule.getPendingCount() && !(pendingRegenAttachments && pendingRegenAttachments.length)) {
    _enqueueSend(msg);
    _armOutboxRetry();
    _releaseSendFlag();
    return true;
  }
  return false;
}
