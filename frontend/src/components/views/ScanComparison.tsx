'use client';
import { useState, useEffect } from 'react';
import { ArrowLeft, Loader2 } from 'lucide-react';
import { useTranslations } from '@/lib/i18n';
import { getScan } from '@/lib/api';
import { diffResults, flattenResults, type DiffStatus } from '@/lib/scan-diff';
import type { ScanMeta, ScanResults as ScanResultsType } from '@/lib/types';

type FullScan = ScanMeta & { results: ScanResultsType };

interface Props {
  scanIdA: string;
  scanIdB: string;
  onBack: () => void;
}

const STATUS_STYLE: Record<DiffStatus, string> = {
  added: 'bg-green/10 text-green',
  removed: 'bg-red/10 text-red',
  changed: 'bg-yellow/10 text-yellow',
  same: '',
};

export function ScanComparison({ scanIdA, scanIdB, onBack }: Props) {
  const { t } = useTranslations();
  const [scanA, setScanA] = useState<FullScan | null>(null);
  const [scanB, setScanB] = useState<FullScan | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(false);
  const [showUnchanged, setShowUnchanged] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    (async () => {
      setLoading(true);
      setError(false);
      try {
        const [a, b] = await Promise.all([getScan(scanIdA, signal), getScan(scanIdB, signal)]);
        if (signal.aborted) return;
        if ([a, b].some(scan => scan.status !== 'completed' || !scan.results || typeof scan.results !== 'object')) {
          setError(true);
        } else {
          setScanA(a);
          setScanB(b);
        }
      } catch {
        if (!signal.aborted) setError(true);
      }
      if (!signal.aborted) setLoading(false);
    })();
    return () => controller.abort();
  }, [scanIdA, scanIdB]);

  if (loading) {
    return (
      <div className="flex items-center justify-center h-64">
        <Loader2 size={24} className="spin text-blue" />
      </div>
    );
  }

  if (error || !scanA || !scanB) {
    return (
      <div className="p-6">
        <button onClick={onBack} className="flex items-center gap-1 text-text-3 hover:text-text-1 text-sm mb-4">
          <ArrowLeft size={14} /> {t('compare.back')}
        </button>
        <div className="text-red text-sm">{error ? t('compare.failedToLoad') : t('compare.scansNotFound')}</div>
      </div>
    );
  }

  const flatA = flattenResults(scanA.results);
  const flatB = flattenResults(scanB.results);
  const diff = diffResults(flatA, flatB);
  const filtered = showUnchanged ? diff : diff.filter(r => r.status !== 'same');
  const stats = {
    added: diff.filter(r => r.status === 'added').length,
    removed: diff.filter(r => r.status === 'removed').length,
    changed: diff.filter(r => r.status === 'changed').length,
    same: diff.filter(r => r.status === 'same').length,
  };

  return (
    <div className="p-4 md:p-6 max-w-6xl mx-auto">
      <button onClick={onBack} className="flex items-center gap-1 text-text-3 hover:text-text-1 text-sm mb-4">
        <ArrowLeft size={14} /> {t('compare.back')}
      </button>

      <h2 className="text-lg font-bold text-text-1 mb-4">{t('compare.title')}</h2>

      <div className="grid grid-cols-2 gap-4 mb-4">
        <div className="bg-surface-2 rounded-lg p-3 border border-border-1">
          <div className="text-[10px] font-semibold text-text-3 uppercase mb-1">{t('compare.scanA')}</div>
          <div className="text-sm font-mono text-text-1">{scanA.target}</div>
          <div className="text-[10px] text-text-3">{scanA.scan_type} &middot; {scanA.started_at ? new Date(scanA.started_at).toLocaleString() : 'N/A'}</div>
        </div>
        <div className="bg-surface-2 rounded-lg p-3 border border-border-1">
          <div className="text-[10px] font-semibold text-text-3 uppercase mb-1">{t('compare.scanB')}</div>
          <div className="text-sm font-mono text-text-1">{scanB.target}</div>
          <div className="text-[10px] text-text-3">{scanB.scan_type} &middot; {scanB.started_at ? new Date(scanB.started_at).toLocaleString() : 'N/A'}</div>
        </div>
      </div>

      <div className="flex items-center gap-3 mb-3 text-[10px]">
        <span className="text-green font-semibold">+{stats.added} {t('compare.added')}</span>
        <span className="text-red font-semibold">-{stats.removed} {t('compare.removed')}</span>
        <span className="text-yellow font-semibold">~{stats.changed} {t('compare.changed')}</span>
        <span className="text-text-3">{stats.same} {t('compare.unchanged')}</span>
        <label className="flex items-center gap-1 ml-auto text-text-3 cursor-pointer">
          <input type="checkbox" checked={showUnchanged} onChange={e => setShowUnchanged(e.target.checked)} className="rounded" />
          {t('compare.showUnchanged')}
        </label>
      </div>

      {filtered.length === 0 ? (
        <div className="text-text-3 text-sm text-center py-8">{t('compare.noDifferences')}</div>
      ) : (
        <div className="border border-border-1 rounded-lg overflow-hidden">
          <table className="w-full text-[11px]">
            <thead>
              <tr className="bg-surface-2 text-text-3">
                <th className="text-left px-3 py-2 font-semibold w-1/4">{t('compare.field')}</th>
                <th className="text-left px-3 py-2 font-semibold w-[37.5%]">{t('compare.scanA')}</th>
                <th className="text-left px-3 py-2 font-semibold w-[37.5%]">{t('compare.scanB')}</th>
              </tr>
            </thead>
            <tbody>
              {filtered.map(row => (
                <tr key={row.key} className={`border-t border-border-1 ${STATUS_STYLE[row.status]}`}>
                  <td className="px-3 py-1.5 font-mono font-medium">{row.key}</td>
                  <td className="px-3 py-1.5 font-mono break-all max-w-0">
                    <span className="line-clamp-2">{row.valA ?? '-'}</span>
                  </td>
                  <td className="px-3 py-1.5 font-mono break-all max-w-0">
                    <span className="line-clamp-2">{row.valB ?? '-'}</span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
