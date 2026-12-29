'use client';
import { useState, useEffect, useRef, useCallback } from 'react';
import { Topbar } from './Topbar';
import { KeyboardShortcutsPanel } from './KeyboardShortcutsPanel';
import { useShortcutsPanel } from '@/lib/useShortcutsPanel';
import { Sidebar } from './Sidebar';
import { IdleView } from './views/IdleView';
import { ScanProgress } from './views/ScanProgress';
import { ScanResults } from './views/ScanResults';
import { ResultsSkeleton } from './ResultsSkeleton';
import { ToolPanels } from './tools/ToolPanels';
import { ScanComparison } from './views/ScanComparison';
import { WatchlistView } from './views/WatchlistView';
import { startScan, getWsUrl, getScan, getUsage } from '@/lib/api';
import { detectScanType, normalizeScanTarget } from '@/lib/scan-target';
import { useTranslations } from '@/lib/i18n';
import { MODULE_MAP } from './Sidebar';
import type { ScanType, ScanStatus, ToolMode, ScanResults as ScanResultsType, ScanMeta, LiveModuleStatus, UsageData } from '@/lib/types';

type View = 'idle' | 'tool' | 'scanning' | 'results' | 'compare' | 'watchlist';
type StoredScan = Omit<ScanMeta, 'status'> & {
  scan_id?: string;
  status: ScanStatus | 'error';
  error?: string;
  progress?: { type: string; module: string; status?: string; reason?: string; error?: string }[];
  results?: ScanResultsType & { opsec_score?: ScanResultsType['opsec'] };
};

const LIVE_STATUSES: readonly LiveModuleStatus[] = ['ok', 'skipped', 'rate_limited', 'error', 'running'];

function toLiveStatus(status: unknown): LiveModuleStatus {
  return typeof status === 'string' && (LIVE_STATUSES as readonly string[]).includes(status)
    ? (status as LiveModuleStatus)
    : 'ok';
}

function moduleDoneLine(msg: { module: string; status?: string; reason?: string; error?: string }): string {
  const detail = msg.reason || msg.error;
  switch (msg.status) {
    case 'skipped': return `⊘ ${msg.module}: skipped${detail ? ` - ${detail}` : ''}`;
    case 'rate_limited': return `⏳ ${msg.module}: rate limited${detail ? ` - ${detail}` : ''}`;
    case 'error': return `✗ ${msg.module}: ${detail || 'error'}`;
    default: return `✓ ${msg.module}`;
  }
}

export function App() {
  const [view, setView] = useState<View>('idle');
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [toolMode, setToolMode] = useState<ToolMode>(null);
  const { t } = useTranslations();
  const current = useRef(0);
  const [scanStatus, setScanStatus] = useState<ScanStatus>('idle');
  const [scanMeta, setScanMeta] = useState<(ScanMeta & { results: ScanResultsType }) | null>(null);
  const [progressLog, setProgressLog] = useState<string[]>([]);
  const [scanTarget, setScanTarget] = useState('');
  const [moduleStatuses, setModuleStatuses] = useState<Record<string, LiveModuleStatus>>({});
  const [totalModules, setTotalModules] = useState(0);
  const [compareIds, setCompareIds] = useState<[string, string] | null>(null);
  const [usage, setUsage] = useState<UsageData | null>(null);
  const [isStarting, setIsStarting] = useState(false);
  const { isOpen: isShortcutsOpen, open: openShortcuts, close: closeShortcuts } = useShortcutsPanel();
  const wsRef = useRef<WebSocket | null>(null);
  const wsTimeout = useRef<number | undefined>(undefined);
  const pendingRead = useRef<AbortController | null>(null);
  const urlScanStarted = useRef(false);
  const usageLimitedRef = useRef(true);

  const invalidate = useCallback(() => {
    current.current++;
    window.clearTimeout(wsTimeout.current);
    pendingRead.current?.abort();
    wsRef.current?.close();
    wsRef.current = null;
    return current.current;
  }, []);

  const handleHome = useCallback(() => {
    invalidate();
    setView('idle');
    setToolMode(null);
    setIsStarting(false);
    setScanStatus('idle');
    setScanMeta(null);
    setProgressLog([]);
    setScanTarget('');
    setModuleStatuses({});
    setTotalModules(0);
    setCompareIds(null);
  }, [invalidate]);

  const handleTool = useCallback((mode: ToolMode) => {
    setToolMode(mode);
    setView('tool');
  }, []);

  const handleWatchlist = useCallback(() => {
    invalidate();
    setIsStarting(false);
    setScanStatus('idle');
    setView('watchlist');
  }, [invalidate]);

  const handleUsageRefresh = useCallback(async () => {
    if (!usageLimitedRef.current) return;

    try {
      const data = await getUsage();
      setUsage(data);

      if (data.limit === null) {
        usageLimitedRef.current = false;
      }
    } catch {
      setUsage(null);
    }
  }, []);

  const showFailure = useCallback((message: string) => {
    setScanStatus('failed');
    setIsStarting(false);
    setProgressLog([message]);
    setView('scanning');
  }, []);

  const loadScan = useCallback(async (id: string, operation: number) => {
    const request = new AbortController();
    pendingRead.current = request;
    // At 2.5 seconds per poll, a viewer stays below the API limit of 30/min.
    let failures = 0;
    for (let attempt = 0; attempt < 360 && operation === current.current; attempt++) {
      if (attempt) await new Promise(resolve => setTimeout(resolve, 2500));
      if (operation !== current.current) return;
      try {
        const data = await getScan(id, request.signal) as unknown as StoredScan;
        if (operation !== current.current) return;
        failures = 0;
        setScanTarget(data.target);
        if (data.status === 'completed' && data.results) {
          const results = data.results;
          setScanMeta({
            ...data, status: 'completed', id: data.scan_id ?? data.id ?? id,
            results: { ...results, opsec: results.opsec ?? results.opsec_score },
          });
          setScanStatus('completed');
          setView('results');
          return;
        }
        if (data.status !== 'running') {
          showFailure(data.error || 'Scan did not return results.');
          return;
        }
        const lines: string[] = [];
        const statuses: Record<string, LiveModuleStatus> = {};
        for (const msg of data.progress ?? []) {
          if (msg.type === 'module_start') {
            lines.push('→ ' + msg.module);
            statuses[msg.module] = 'running';
          } else if (msg.type === 'module_done') {
            lines.push(moduleDoneLine(msg));
            statuses[msg.module] = toLiveStatus(msg.status);
          }
        }
        setProgressLog(lines);
        setModuleStatuses(statuses);
        setTotalModules(data.modules?.length ?? 0);
      } catch (error) {
        if (operation !== current.current) return;
        const message = error instanceof Error ? error.message : 'Failed to load scan.';
        if (/^HTTP 4(?!29)/.test(message) || ++failures >= 4) {
          showFailure(message);
          return;
        }
      }
    }
    if (operation === current.current) showFailure('Progress timed out. Check scan history for results.');
  }, [showFailure]);

  const handleLoadScan = useCallback((id: string) => {
    const operation = invalidate();
    setScanTarget('');
    setProgressLog([]);
    setModuleStatuses({});
    setTotalModules(0);
    setIsStarting(false);
    setScanStatus('running');
    setView('scanning');
    void loadScan(id, operation);
  }, [invalidate, loadScan]);

  const handleCompare = useCallback((a: string, b: string) => {
    invalidate();
    setIsStarting(false);
    setScanStatus('idle');
    setCompareIds([a, b]);
    setView('compare');
  }, [invalidate]);

  const connectWs = useCallback((id: string, operation: number) => {
    let ws: WebSocket;
    try {
      ws = new WebSocket(getWsUrl(id));
    } catch {
      void loadScan(id, operation);
      return;
    }
    wsRef.current = ws;
    const active = () => operation === current.current && wsRef.current === ws;
    const fallback = () => {
      if (!active()) return;
      window.clearTimeout(wsTimeout.current);
      wsRef.current = null;
      ws.close();
      void loadScan(id, operation);
    };
    // Proxies can leave a socket pending or connected without forwarding data.
    // The backend sends a heartbeat every 20 seconds while a worker is quiet.
    const resetTimeout = () => {
      if (!active()) return;
      window.clearTimeout(wsTimeout.current);
      wsTimeout.current = window.setTimeout(fallback, 45000);
    };
    wsTimeout.current = window.setTimeout(fallback, 12000);
    ws.onopen = resetTimeout;
    ws.onmessage = (e) => {
      if (!active()) return;
      resetTimeout();
      try {
        const msg = JSON.parse(e.data);
        if (msg.type === 'module_start') {
          setProgressLog(prev => [...prev, '→ ' + msg.module]);
          setModuleStatuses(prev => ({ ...prev, [msg.module]: 'running' }));
        } else if (msg.type === 'module_done') {
          setModuleStatuses(prev => ({ ...prev, [msg.module]: toLiveStatus(msg.status) }));
          setProgressLog(prev => [...prev, moduleDoneLine(msg)]);
        } else if (msg.type === 'scan_error') {
          window.clearTimeout(wsTimeout.current);
          wsRef.current = null;
          ws.close();
          showFailure(msg.error || 'Scan failed.');
        } else if (msg.type === '_done' || msg.type === 'error') {
          fallback();
        }
      } catch {
        fallback();
      }
    };
    ws.onerror = fallback;
    ws.onclose = fallback;
  }, [loadScan, showFailure]);

  const handleScan = useCallback(async (target: string, type: ScanType, modules: string[]) => {
    const operation = invalidate();
    setScanTarget(target);
    setProgressLog([]);
    setModuleStatuses({});
    setTotalModules(modules.length);
    setScanMeta(null);
    setIsStarting(true);
    setScanStatus('running');
    setView('scanning');
    try {
      const { scan_id } = await startScan(target, type, modules);
      if (operation !== current.current) return;
      setIsStarting(false);
      connectWs(scan_id, operation);
      void handleUsageRefresh();
    } catch (error) {
      if (operation === current.current) showFailure(error instanceof Error ? error.message : 'Failed to start scan.');
    }
  }, [connectWs, handleUsageRefresh, invalidate, showFailure]);


  useEffect(() => {
    const timer = window.setTimeout(() => {
      if (urlScanStarted.current) return;
      const raw = new URLSearchParams(window.location.search).get('target');
      if (!raw) return;
      urlScanStarted.current = true;
      const target = normalizeScanTarget(raw);
      if (!target) return;
      const type = detectScanType(target);
      window.history.replaceState({}, '', window.location.pathname);
      handleScan(target, type, MODULE_MAP[type]);
    }, 0);
    return () => window.clearTimeout(timer);
  }, [handleScan]);

  useEffect(() => {
    const timer = window.setTimeout(handleUsageRefresh, 0);
    return () => window.clearTimeout(timer);
  }, [handleUsageRefresh]);

  useEffect(() => {
    return () => { invalidate(); };
  }, [invalidate]);

  return (
    <div className="flex flex-col min-h-screen">
      <Topbar status={scanStatus} usage={usage} onHome={handleHome} onWatchlist={handleWatchlist} onMenuToggle={() => setSidebarOpen(v => !v)} onShortcuts={openShortcuts} />
      <div className="flex flex-1 relative">
        {sidebarOpen && <div onClick={() => setSidebarOpen(false)} className="fixed inset-0 bg-black/50 z-40 md:hidden" />}
        <Sidebar onScan={handleScan} onLoadScan={handleLoadScan} onCompare={handleCompare} isRunning={scanStatus === 'running'} isStarting={isStarting} isOpen={sidebarOpen} onClose={() => setSidebarOpen(false)} />
        <main className="flex-1 min-w-0 relative z-10">
          {view === 'idle' && <IdleView onTool={handleTool} onScan={handleScan} isStarting={isStarting} />}
          {view === 'tool' && toolMode && (
            <ToolPanels mode={toolMode} onBack={() => setView('idle')} />
          )}
          {view === 'scanning' && scanStatus === 'failed' && (
            <section role="alert" className="card m-6 p-5 space-y-3">
              <h2 className="font-semibold text-red">{t('topbar.failed')}</h2>
              <p className="text-sm break-words">{progressLog.at(-1)}</p>
              <button type="button" className="btn-ghost" onClick={handleHome}>{t('toolPanels.back')}</button>
            </section>
          )}
          {view === 'scanning' && scanStatus === 'running' && (
            <>
              <ScanProgress log={progressLog} target={scanTarget} moduleStatuses={moduleStatuses} totalModules={totalModules} />
              <ResultsSkeleton />
            </>
          )}
          {view === 'results' && scanMeta && (
            <ScanResults scan={scanMeta} onHome={handleHome} />
          )}
          {view === 'compare' && compareIds && (
            <ScanComparison scanIdA={compareIds[0]} scanIdB={compareIds[1]} onBack={handleHome} />
          )}
          {view === 'watchlist' && <WatchlistView onBack={handleHome} />}
        </main>
      </div>
      <KeyboardShortcutsPanel isOpen={isShortcutsOpen} onClose={closeShortcuts} />
    </div>
  );
}
