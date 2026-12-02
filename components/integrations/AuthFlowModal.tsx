/**
 * AuthFlowModal Component
 * 
 * Modal for handling different authentication flows:
 * - OAuth2 (opens browser, waits for callback)
 * - Telegram MTProto (phone + code)
 * - Credentials (form-based)
 *
 * 2026-12-01 (owner: "connect it"): every flow only waited a second on a timer and closed - nothing reached the
 * backend. Now: OAuth -> /api/integrations/{id}/oauth/start (client id kept in the keyring, loopback redirect,
 * backend/integrations/oauth_flow); credentials -> WS integration_credentials_auth (CredentialsHandler, then the
 * integration starts). The result comes back through IntegrationsContext (pendingAuth cleared = done, error = why).
 * The Telegram ACCOUNT login (MTProto) is not built on the backend: the modal says so instead of pretending.
 */

'use client';

import React, { useState, useCallback, useEffect } from 'react';
import { useIntegrationsContext } from '@/contexts/IntegrationsContext';
import { motion, AnimatePresence } from 'framer-motion';
import { X, ExternalLink, Lock, Shield, CheckCircle2, Loader2 } from 'lucide-react';
import { AuthType, AuthConfig, AuthField } from '@/hooks/useIntegrations';

interface AuthFlowModalProps {
  isOpen: boolean;
  onClose: () => void;
  authData: {
    integrationId: string;
    authType: AuthType;
    authConfig: AuthConfig;
  } | null;
}

export function AuthFlowModal({ isOpen, onClose, authData }: AuthFlowModalProps) {
  if (!isOpen || !authData) return null;

  const { authType, authConfig } = authData;

  return (
    <AnimatePresence>
      {isOpen && (
        <motion.div
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          className="fixed inset-0 z-[100] flex items-center justify-center p-4 bg-black/60 backdrop-blur-sm"
          onClick={onClose}
        >
          <motion.div
            initial={{ scale: 0.95, opacity: 0 }}
            animate={{ scale: 1, opacity: 1 }}
            exit={{ scale: 0.95, opacity: 0 }}
            onClick={(e) => e.stopPropagation()}
            className="relative w-full max-w-md overflow-hidden rounded-2xl bg-gradient-to-br from-gray-900 to-gray-950 border border-white/[0.08] shadow-2xl"
          >
            {/* Header gradient */}
            <div className="absolute inset-x-0 top-0 h-1 bg-gradient-to-r from-blue-500 via-purple-500 to-pink-500" />
            
            {/* Content based on auth type */}
            {authType === 'oauth2' && (
              <OAuthFlowContent integrationId={authData.integrationId} config={authConfig} onClose={onClose} />
            )}
            {authType === 'telegram_mtproto' && (
              <TelegramFlowContent config={authConfig} onClose={onClose} />
            )}
            {authType === 'credentials' && (
              <CredentialsFlowContent integrationId={authData.integrationId} config={authConfig} onClose={onClose} />
            )}
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}

// OAuth2 Flow Content - a real start (backend/integrations/oauth_flow)
type OAuthInfo = { provider: string; scopes: string[]; client_id_set: boolean; client_secret_set: boolean; client_secret_needed?: boolean; client_id_builtin?: boolean; redirect_uri: string; running?: boolean; result?: { status: 'ok' | 'error'; error?: string; at: number } | null }
const PROVIDER_HELP: Record<string, string> = {
  google: 'Google Cloud console > APIs & Services > Credentials > Create OAuth client ID > Desktop app (enable the Gmail API first)',
  microsoft: 'Azure portal > App registrations > New registration > Mobile and desktop applications redirect',
  discord: 'Discord Developer Portal > Applications > New Application > OAuth2 > Redirects',
};

function OAuthFlowContent({ integrationId, config, onClose }: { integrationId: string; config: AuthConfig; onClose: () => void }) {
  const { error } = useIntegrationsContext();
  const [info, setInfo] = useState<OAuthInfo | null>(null);
  const [clientId, setClientId] = useState('');
  const [secret, setSecret] = useState('');
  const [isConnecting, setIsConnecting] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  // the provider's sign-in address: shown as a link (the backend runs in the background and may not be able to
  // open a browser window you can see)
  const [authUrl, setAuthUrl] = useState<string | null>(null);

  useEffect(() => {
    fetch(`/api/integrations/${integrationId}/oauth`).then((r) => r.json()).then(setInfo).catch(() => setMsg('the sign-in details did not load'));
  }, [integrationId]);
  // While it waits, read the flow's own result every 2 s (a WebSocket push can be missed: live 2026-12-01 the form
  // kept saying "sign in..." after Google had already been refused). Error -> say why (the form asks again for a
  // secret Google refused); ok -> close.
  useEffect(() => {
    if (!isConnecting) return;
    const t = setInterval(async () => {
      try {
        const d: OAuthInfo = await fetch(`/api/integrations/${integrationId}/oauth`).then((r) => r.json());
        if (d.result?.status === 'error') { setIsConnecting(false); setAuthUrl(null); setInfo(d); setMsg(d.result.error || 'The sign-in failed.'); }
        else if (d.result?.status === 'ok') { setIsConnecting(false); onClose(); }
      } catch { /* try again on the next tick */ }
    }, 2000);
    return () => clearInterval(t);
  }, [isConnecting, integrationId, onClose]);
  void error;

  const handleConnect = useCallback(async () => {
    setIsConnecting(true);
    setMsg(null);
    try {
      const r = await fetch(`/api/integrations/${integrationId}/oauth/start`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ client_id: clientId, client_secret: secret }),
      });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) { setIsConnecting(false); setMsg(d.detail || `could not start (${r.status})`); return; }
      setInfo(d); setClientId(''); setSecret('');
      // the BACKEND opened the page in your normal browser (Google refuses sign-ins inside app browsers)
      if (d.auth_url) setAuthUrl(d.auth_url);
      setMsg('Sign in on the page that opened in your browser (Chrome, Edge...). If you do not see it, press the '
        + 'button below. This closes by itself when it is done.');
    } catch (e) {
      setIsConnecting(false);
      setMsg(e instanceof Error ? e.message : 'could not start');
    }
  }, [integrationId, clientId, secret]);

  const provider = info?.provider || config.provider || 'Service';
  const needClient = info !== null && !info.client_id_set;
  // the id ships with IRIS: only the secret may still be missing (Google needs it for the token exchange)
  const needSecret = info !== null && info.client_id_set && !!info.client_secret_needed && !info.client_secret_set;

  return (
    <div className="p-6">
      <button onClick={onClose} className="absolute top-4 right-4 p-2 rounded-lg hover:bg-white/[0.05] transition-colors">
        <X className="w-4 h-4 text-white/50" />
      </button>
      <div className="w-14 h-14 mx-auto mb-4 rounded-2xl bg-gradient-to-br from-blue-500/20 to-purple-500/20 flex items-center justify-center border border-white/[0.08]">
        <Shield className="w-6 h-6 text-blue-400" />
      </div>
      <h2 className="text-[16px] font-semibold text-white/90 text-center mb-2 capitalize">Connect {integrationId} ({provider})</h2>

      <div className="mb-4">
        <p className="text-[11px] text-white/50 uppercase tracking-wider mb-2 text-center">This will allow IRIS to:</p>
        <ul className="space-y-1.5">
          {(info?.scopes || config.scopes || []).map((scope, idx) => (
            <li key={idx} className="flex items-center gap-2 text-[12px] text-white/70">
              <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400 flex-shrink-0" />
              <span>{scope.replace(/https?:\/\//, '').replace(/www\.googleapis\.com\/auth\//, '').replace(/\./g, ' ')}</span>
            </li>
          ))}
        </ul>
      </div>

      {needSecret && (
        <div className="space-y-2 mb-4">
          <p className="text-[10px] text-white/50 leading-relaxed">
            IRIS has its {provider} sign-in app built in. Enter its client secret once; it stays in this computer&apos;s keyring.
          </p>
          <input value={secret} onChange={(e) => setSecret(e.target.value)} placeholder="Client secret" type="password" autoComplete="off"
            className="w-full px-3 py-2 rounded-lg bg-white/[0.05] border border-white/[0.08] text-white text-[12px] placeholder:text-white/30 focus:outline-none" />
        </div>
      )}
      {needClient && (
        <div className="space-y-2 mb-4">
          <p className="text-[10px] text-white/50 leading-relaxed">
            IRIS needs your own {provider} sign-in app (once). Create it in: {PROVIDER_HELP[provider] || 'the provider\'s developer console'}.
            Add this redirect address to it:
          </p>
          <code className="block text-[10px] break-all px-2 py-1.5 rounded bg-white/[0.05] border border-white/[0.08] text-white/80 select-all">{info?.redirect_uri}</code>
          <input value={clientId} onChange={(e) => setClientId(e.target.value)} placeholder="Client ID" autoComplete="off"
            className="w-full px-3 py-2 rounded-lg bg-white/[0.05] border border-white/[0.08] text-white text-[12px] placeholder:text-white/30 focus:outline-none" />
          <input value={secret} onChange={(e) => setSecret(e.target.value)} placeholder="Client secret (if the provider gives one)" type="password" autoComplete="off"
            className="w-full px-3 py-2 rounded-lg bg-white/[0.05] border border-white/[0.08] text-white text-[12px] placeholder:text-white/30 focus:outline-none" />
        </div>
      )}

      <div className="flex items-start gap-2 p-3 rounded-lg bg-white/[0.03] border border-white/[0.05] mb-4">
        <Lock className="w-3.5 h-3.5 text-white/40 mt-0.5 flex-shrink-0" />
        <p className="text-[10px] text-white/40 leading-relaxed">
          The client and your sign-in tokens stay on this computer: the client in the keyring, the tokens encrypted.
        </p>
      </div>
      {msg && <p className="text-[11px] mb-3" style={{ color: isConnecting ? 'rgba(255,255,255,0.65)' : '#f87171' }}>{msg}</p>}
      {authUrl && isConnecting && (
        <button type="button"
          onClick={() => { fetch(`/api/integrations/${integrationId}/oauth/open`, { method: 'POST' }).catch(() => {}); }}
          className="mb-4 flex items-center justify-center gap-2 w-full py-2.5 rounded-lg bg-white/[0.08] hover:bg-white/[0.12] text-white text-[12px] font-medium">
          <ExternalLink className="w-3.5 h-3.5" /> Open the {provider} sign-in page in my browser
        </button>
      )}

      <div className="flex gap-3">
        <button onClick={onClose} className="flex-1 py-2.5 rounded-lg bg-white/[0.05] hover:bg-white/[0.08] text-white/70 text-[12px] font-medium transition-colors">Cancel</button>
        <button onClick={handleConnect} disabled={isConnecting || info === null || (needClient && !clientId.trim()) || (needSecret && !secret.trim())}
          className="flex-1 py-2.5 rounded-lg bg-gradient-to-r from-blue-500 to-purple-500 hover:from-blue-400 hover:to-purple-400 text-white text-[12px] font-medium transition-all disabled:opacity-50 flex items-center justify-center gap-2">
          {isConnecting ? (<><Loader2 className="w-3.5 h-3.5 animate-spin" /> Waiting for the browser...</>) : (<><ExternalLink className="w-3.5 h-3.5" /> Connect</>)}
        </button>
      </div>
    </div>
  );
}

// Telegram Flow Content - the ACCOUNT login (MTProto) is not built on the backend (ws_handlers._handle_telegram_auth
// answers "code_sent" without sending anything); say so instead of a pretend phone + code form.
function TelegramFlowContent({ config, onClose }: { config: AuthConfig; onClose: () => void }) {
  void config;
  return (
    <div className="p-6">
      <button onClick={onClose} className="absolute top-4 right-4 p-2 rounded-lg hover:bg-white/[0.05] transition-colors">
        <X className="w-4 h-4 text-white/50" />
      </button>
      <h2 className="text-[16px] font-semibold text-white/90 text-center mb-2">Telegram account</h2>
      <p className="text-[12px] text-white/60 leading-relaxed mb-3">
        Signing IRIS in as your own Telegram account is not built yet: it needs a Telegram API id from my.telegram.org
        and a login library on this computer.
      </p>
      <p className="text-[12px] text-white/60 leading-relaxed mb-5">
        To get alerts and messages from IRIS in Telegram now, use the Telegram <b>bot</b>: Settings &rsaquo; Customize &rsaquo;
        Notifications &rsaquo; Telegram bot.
      </p>
      <button onClick={onClose} className="w-full py-2.5 rounded-lg bg-white/[0.05] hover:bg-white/[0.08] text-white/70 text-[12px] font-medium">Close</button>
    </div>
  );
}

// Credentials Flow Content
function CredentialsFlowContent({ integrationId, config, onClose }: { integrationId: string; config: AuthConfig; onClose: () => void }) {
  const { submitCredentials, error } = useIntegrationsContext();
  const [values, setValues] = useState<Record<string, string>>({});
  const [isLoading, setIsLoading] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  void onClose;  // success closes the modal through the context (pendingAuth cleared)

  useEffect(() => { if (error && isLoading) { setIsLoading(false); setMsg(error); } }, [error, isLoading]);

  const handleSubmit = useCallback(async (e: React.FormEvent) => {
    e.preventDefault();
    setIsLoading(true);
    setMsg(null);
    const filled: Record<string, string> = {};
    for (const f of (config.fields || [])) {
      const v = values[f.key] ?? (f.default != null ? String(f.default) : '');
      if (v !== '') filled[f.key] = v;
    }
    try {
      await submitCredentials(integrationId, filled);
    } catch (err) {
      setIsLoading(false);
      setMsg(err instanceof Error ? err.message : 'not sent');
    }
  }, [integrationId, values, config.fields, submitCredentials]);

  const handleChange = (key: string, value: string) => {
    setValues(prev => ({ ...prev, [key]: value }));
  };

  const fields = config.fields || [];

  return (
    <div className="p-6">
      <button
        onClick={onClose}
        className="absolute top-4 right-4 p-2 rounded-lg hover:bg-white/[0.05] transition-colors"
      >
        <X className="w-4 h-4 text-white/50" />
      </button>

      <div className="w-14 h-14 mx-auto mb-4 rounded-2xl bg-gradient-to-br from-amber-500/20 to-orange-500/20 flex items-center justify-center border border-white/[0.08]">
        <Lock className="w-6 h-6 text-amber-400" />
      </div>

      <h2 className="text-[16px] font-semibold text-white/90 text-center mb-1 capitalize">
        Connect {integrationId.replace(/_/g, ' ')}
      </h2>
      <p className="text-[11px] text-white/50 text-center mb-6">
        {integrationId === 'discord'
          ? 'Your bot from the Discord Developer Portal. Turn on Message Content and Server Members under Bot > Privileged Gateway Intents.'
          : 'Enter the account details. They stay on this computer, encrypted.'}
      </p>

      {msg && <p className="text-[11px] mb-3" style={{ color: '#f87171' }}>{msg}</p>}
      <form onSubmit={handleSubmit} className="space-y-4">
        {fields.map((field: AuthField) => (
          <div key={field.key}>
            <label className="block text-[10px] text-white/50 uppercase tracking-wider mb-2">
              {field.label}
            </label>
            <input
              type={field.type === 'password' ? 'password' : field.type === 'email' ? 'email' : 'text'}
              value={values[field.key] || ''}
              onChange={(e) => handleChange(field.key, e.target.value)}
              placeholder={field.default?.toString() || ''}
              className="w-full px-3 py-2.5 rounded-lg bg-white/[0.05] border border-white/[0.08] text-white text-[13px] placeholder:text-white/30 focus:outline-none focus:border-white/20 transition-colors"
            />
          </div>
        ))}

        <div className="pt-2 flex gap-3">
          <button
            type="button"
            onClick={onClose}
            className="flex-1 py-2.5 rounded-lg bg-white/[0.05] hover:bg-white/[0.08] text-white/70 text-[12px] font-medium transition-colors"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={isLoading || fields.some(f => !f.optional && f.required !== false && !values[f.key])}
            className="flex-1 py-2.5 rounded-lg bg-gradient-to-r from-amber-500 to-orange-500 hover:from-amber-400 hover:to-orange-400 text-white text-[12px] font-medium transition-all disabled:opacity-50 flex items-center justify-center gap-2"
          >
            {isLoading ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : 'Connect'}
          </button>
        </div>
        {isLoading && (
          <p className="text-[10px] text-white/45 text-center">
            Checking and connecting. The first start can take up to a minute on this computer.
          </p>
        )}
      </form>
    </div>
  );
}
