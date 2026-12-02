/**
 * IntegrationListPanel Component
 * 
 * Container for integration list in SidePanel.
 * Groups by category, shows "Browse Marketplace" button at bottom.
 * 
 * @spec Group by category, collapsible headers, scrollable list
 */

'use client';

import React, { useCallback, useMemo } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { ChevronDown, ChevronRight, Store, Loader2 } from 'lucide-react';
import { Integration } from '@/contexts/IntegrationsContext';
import { useIntegrationsContext } from '@/contexts/IntegrationsContext';
import { useDashboardTheme, dashboardThemes } from '@/contexts/DashboardThemeContext';
import { IntegrationCompactCard } from './IntegrationCompactCard';
import { AuthFlowModal } from './AuthFlowModal';

type IntegrationCategory = 'email' | 'messaging' | 'productivity' | 'other';

interface IntegrationListPanelProps {
}

const categoryLabels: Record<IntegrationCategory, string> = {
  email: 'Email',
  messaging: 'Messaging',
  productivity: 'Productivity',
  other: 'Other',
};

const categoryOrder: IntegrationCategory[] = ['email', 'messaging', 'productivity', 'other'];

export function IntegrationListPanel(_props: IntegrationListPanelProps = {}) {
  const themeName = useDashboardTheme();
  const theme = dashboardThemes[themeName];
  const glowColor = theme?.glow || 'cyan-400/30';
  const { 
    integrations, 
    isLoading, 
    error, 
    enableIntegration, 
    disableIntegration,
    forgetIntegration,
    restartIntegration,
    pendingAuth,
    clearPendingAuth,
    refreshIntegrations,
  } = useIntegrationsContext();

  // The sign-in form (AuthFlowModal) opens when enabling an integration answers "auth_required" (pendingAuth);
  // when it closes after a sign-in, the list reloads so the new state shows (2026-12-01: it was never mounted).
  const hadAuth = React.useRef(false);
  React.useEffect(() => {
    if (pendingAuth) hadAuth.current = true;
    else if (hadAuth.current) { hadAuth.current = false; refreshIntegrations(); }
  }, [pendingAuth, refreshIntegrations]);
  const authModal = <AuthFlowModal isOpen={pendingAuth !== null} onClose={clearPendingAuth} authData={pendingAuth} />;

  // Group integrations by category
  const groupedIntegrations = useMemo(() => {
    const groups: Record<string, Integration[]> = {};
    
    integrations.forEach(integration => {
      const category = integration.category || 'other';
      if (!groups[category]) {
        groups[category] = [];
      }
      groups[category].push(integration);
    });

    // Sort within each category: enabled first, then alphabetically
    Object.keys(groups).forEach(category => {
      groups[category].sort((a, b) => {
        const aEnabled = a.status === 'running' || a.status === 'auth_pending';
        const bEnabled = b.status === 'running' || b.status === 'auth_pending';
        if (aEnabled && !bEnabled) return -1;
        if (!aEnabled && bEnabled) return 1;
        return a.name.localeCompare(b.name);
      });
    });

    return groups;
  }, [integrations]);

  // Handle toggle
  const handleToggle = useCallback(async (integrationId: string) => {
    const integration = integrations.find(i => i.id === integrationId);
    if (!integration) return;

    const isEnabled = integration.status === 'running' || integration.status === 'auth_pending';
    
    try {
      if (isEnabled) {
        await disableIntegration(integrationId);
      } else {
        await enableIntegration(integrationId);
      }
    } finally {
      // the answer changes the integration's state, but the list kept its old copy (live 2026-12-01: Gmail ran
      // with its 8 tools while the card said "Not configured"): reload the backend's truth
      refreshIntegrations();
    }
  }, [integrations, enableIntegration, disableIntegration, refreshIntegrations]);

  // "new token" / "sign in again": forget the stored credential, then enable -> the backend answers auth_required and
  // the sign-in form opens with empty fields
  const handleNewCredential = useCallback(async (integrationId: string) => {
    try {
      await forgetIntegration(integrationId);
      await enableIntegration(integrationId);
    } finally {
      refreshIntegrations();
    }
  }, [forgetIntegration, enableIntegration, refreshIntegrations]);

  const handleReconnect = useCallback(async (integrationId: string) => {
    try {
      await restartIntegration(integrationId);
    } finally {
      refreshIntegrations();
    }
  }, [restartIntegration, refreshIntegrations]);

  if (isLoading) {
    return (
      <div className="flex flex-col items-center justify-center h-40 gap-3">
        <Loader2 className="w-6 h-6 animate-spin text-white/50" />
        <span className="text-xs text-white/50">Loading integrations...</span>
      </div>
    );
  }

  // a sign-in error also lands in `error`: the "failed to load" screen is only for a list that did not load
  if (error && integrations.length === 0) {
    return (
      <div className="flex flex-col items-center justify-center h-40 px-4 text-center">
        <span className="text-xs text-rose-400 mb-2">Failed to load integrations</span>
        <span className="text-[10px] text-white/40">{error}</span>
      </div>
    );
  }

  if (integrations.length === 0) {
    return (
      <div className="flex flex-col items-center justify-center h-40 px-4 text-center">
        <Store className="w-8 h-8 text-white/20 mb-2" />
        <span className="text-xs text-white/50 mb-3">No integrations configured</span>
      </div>
    );
  }

  return (
    <div className="flex flex-col h-full">
      {authModal}
      {/* Integration list */}
      <div className="flex-1 overflow-y-auto px-2 py-2 space-y-4 scrollbar-thin">
        {categoryOrder.map(category => {
          const categoryIntegrations = groupedIntegrations[category];
          if (!categoryIntegrations || categoryIntegrations.length === 0) return null;

          return (
            <CategorySection
              key={category}
              category={category}
              integrations={categoryIntegrations}
              onToggle={handleToggle}
              onNewCredential={handleNewCredential}
              onReconnect={handleReconnect}
            />
          );
        })}
      </div>
    </div>
  );
}

// Category section component
interface CategorySectionProps {
  category: string;
  integrations: Integration[];
  onToggle: (id: string) => void;
  onNewCredential: (id: string) => void;
  onReconnect: (id: string) => void;
}

function CategorySection({ category, integrations, onToggle, onNewCredential, onReconnect }: CategorySectionProps) {
  const [isExpanded, setIsExpanded] = React.useState(true);
  const label = categoryLabels[category as IntegrationCategory] || category;

  return (
    <div className="space-y-1.5">
      {/* Category header */}
      <button
        onClick={() => setIsExpanded(!isExpanded)}
        className="w-full flex items-center justify-between px-1 py-0.5
          text-[10px] uppercase tracking-wider font-medium
          text-white/40 hover:text-white/60
          transition-colors duration-200"
      >
        <span>{label}</span>
        <span className="flex items-center gap-1">
          <span className="text-white/30">{integrations.length}</span>
          {isExpanded ? (
            <ChevronDown className="w-3 h-3" />
          ) : (
            <ChevronRight className="w-3 h-3" />
          )}
        </span>
      </button>

      {/* Integration cards */}
      <AnimatePresence initial={false}>
        {isExpanded && (
          <motion.div
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: 'auto', opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={{ duration: 0.2 }}
            className="space-y-1.5 overflow-hidden"
          >
            {integrations.map(integration => (
              <IntegrationCompactCard
                key={integration.id}
                integration={integration}
                onToggle={onToggle}
                onNewCredential={onNewCredential}
                onReconnect={onReconnect}
              />
            ))}
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

export default IntegrationListPanel;
