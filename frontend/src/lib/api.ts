import type { ScanType, ScanResults, ScanMeta, UrlScanResult, CryptoResult, DarkWebResult, QrResult, HeaderAnalysisResult, MetaResult, Watchlist, WatchlistAlert, UsageData } from './types';
import { getPrismApiKey, getPrismApiUrl, getPrismBasePath } from './prism-config';
import { buildApiUrl, buildWsUrl, normalizeBasePath } from './url-utils';

function apiUrl(path: string): string {
  return buildApiUrl(path, getPrismApiUrl(), getPrismBasePath());
}

function backendLabel(): string {
  return getPrismApiUrl() || normalizeBasePath(getPrismBasePath()) || 'same-origin backend';
}

function authHeaders(extra: Record<string, string> = {}): Record<string, string> {
  const apiKey = getPrismApiKey();
  return apiKey ? { 'X-API-Key': apiKey, ...extra } : extra;
}

async function request(path: string, method: string, body?: unknown, signal?: AbortSignal): Promise<Response> {
  const multipart = typeof FormData !== 'undefined' && body instanceof FormData;
  const json = body !== undefined && !multipart;
  let response: Response;
  try {
    response = await fetch(apiUrl(path), {
      method,
      signal,
      headers: authHeaders(json ? { 'Content-Type': 'application/json' } : {}),
      body: multipart ? body : json ? JSON.stringify(body) : undefined,
    });
  } catch (error) {
    if (signal?.aborted) {
      const reason = signal.reason;
      if (reason instanceof Error) throw reason;
      throw error;
    }
    throw new Error(`Cannot reach backend at ${backendLabel()} - is it running?`);
  }
  if (!response.ok) {
    let detail = response.statusText;
    try {
      const payload = await response.json();
      const reason = payload?.detail ?? payload?.error;
      if (typeof reason === 'string') detail = reason;
      if (Array.isArray(reason)) {
        const messages = reason.map(item => item?.msg).filter(message => typeof message === 'string');
        if (messages.length) detail = messages.join(', ');
      }
    } catch {
      // Fall back to the HTTP status for non-JSON responses from proxies.
    }
    throw new Error(`HTTP ${response.status}${detail ? ': ' + detail.slice(0, 200) : ''}`);
  }
  return response;
}

async function jsonRequest<T>(path: string, method: string, body?: unknown, signal?: AbortSignal): Promise<T> {
  const response = await request(path, method, body, signal);
  try {
    return await response.json() as T;
  } catch (error) {
    if (signal?.aborted) throw error;
    throw new Error('Invalid JSON from server');
  }
}

function get<T>(path: string, signal?: AbortSignal): Promise<T> {
  return jsonRequest<T>(path, 'GET', undefined, signal);
}

function post<T>(path: string, body: unknown): Promise<T> {
  return jsonRequest<T>(path, 'POST', body);
}

export async function startScan(target: string, scan_type: ScanType, modules: string[], force_refresh = false): Promise<{ scan_id: string }> {
  return post('/api/scan', { target, scan_type, modules, force_refresh });
}

export function getScan(id: string, signal?: AbortSignal, timeoutMs = 10000): Promise<ScanMeta & { results: ScanResults }> {
  const controller = new AbortController();
  const timer = globalThis.setTimeout(() => {
    controller.abort(new DOMException('Scan read timed out', 'TimeoutError'));
  }, timeoutMs);
  const onAbort = () => controller.abort(signal?.reason);
  if (signal) {
    if (signal.aborted) onAbort();
    else signal.addEventListener('abort', onAbort, { once: true });
  }

  return get(`/api/scan/${id}`, controller.signal).finally(() => {
    globalThis.clearTimeout(timer);
    signal?.removeEventListener('abort', onAbort);
  });
}

export async function scanUrl(url: string): Promise<UrlScanResult> {
  return post('/api/url-scan', { url });
}

export async function lookupMac(mac: string): Promise<import('./types').MacResult> {
  return post('/api/mac-lookup', { mac });
}

export async function lookupCrypto(address: string): Promise<CryptoResult> {
  return post('/api/crypto', { address });
}

export async function searchDarkweb(query: string): Promise<DarkWebResult> {
  return post('/api/darkweb', { query });
}

export async function decodeQr(file: File): Promise<QrResult> {
  const fd = new FormData();
  fd.append('file', file);
  return post('/api/qr-decode', fd);
}

export async function analyzeHeaders(headers: string): Promise<HeaderAnalysisResult> {
  return post('/api/email-headers', { headers });
}

export async function extractMetadata(file: File): Promise<MetaResult> {
  const fd = new FormData();
  fd.append('file', file);
  return post('/api/metadata', fd);
}

export async function generateAiSummary(scan_id: string): Promise<{ summary: string; model: string; error?: string }> {
  return post('/api/ai/summary', { scan_id });
}

export async function sendAiChat(scan_id: string, message: string): Promise<{ reply: string; error?: string }> {
  return post('/api/ai/chat', { scan_id, message });
}

export async function getMapData(scanId: string): Promise<unknown> {
  return get(`/api/scan/${scanId}/map`);
}

export async function getGraphData(scanId: string): Promise<unknown> {
  return get(`/api/scan/${scanId}/graph`);
}

export function getUsage(): Promise<UsageData> {
  return get('/api/usage');
}

export function getWsUrl(scanId: string): string {
  return buildWsUrl(scanId, {
    apiBase: getPrismApiUrl(),
    apiKey: getPrismApiKey(),
    basePath: getPrismBasePath(),
  });
}

export type ScanListItem = {
  scan_id: string;
  target: string;
  scan_type: string;
  status: string;
  started_at: string;
};

export async function listScans(signal?: AbortSignal): Promise<ScanListItem[]> {
  const items = await get<ScanListItem[]>('/api/scans', signal);
  if (!Array.isArray(items) || items.some(item => typeof item?.scan_id !== 'string'
      || typeof item.target !== 'string' || typeof item.scan_type !== 'string')) {
    throw new Error('Invalid scan history from server');
  }
  return items;
}

export function clearScans(): Promise<{ deleted: number }> {
  return jsonRequest('/api/scans', 'DELETE');
}

export async function fetchReportBlob(scanId: string, format: 'html' | 'pdf', lang?: string): Promise<Blob> {
  const suffix = format === 'pdf' ? '/pdf' : '';
  const q = lang ? `?lang=${encodeURIComponent(lang)}` : '';
  const response = await request(`/api/scan/${scanId}/report${suffix}${q}`, 'GET');
  return response.blob();
}

export async function fetchGraphExport(scanId: string, fmt: 'graphml' | 'gexf'): Promise<Blob> {
  const response = await request(`/api/scan/${scanId}/graph/export?fmt=${fmt}`, 'GET');
  return response.blob();
}

export async function listWatchlists(signal?: AbortSignal): Promise<{ watchlists: Watchlist[] }> {
  const data = await get<{ watchlists: Watchlist[] }>('/api/watchlist', signal);
  if (!Array.isArray(data?.watchlists) || data.watchlists.some(item => typeof item?.id !== 'string'
      || typeof item.target !== 'string' || !Array.isArray(item.alerts))) {
    throw new Error('Invalid watchlist data from server');
  }
  return data;
}

export function createWatchlist(body: {
  target: string;
  scan_type: ScanType | 'auto';
  modules: string[];
  interval_hours: number;
  webhook_url?: string;
}): Promise<Watchlist> {
  return post('/api/watchlist', body);
}

export async function deleteWatchlist(id: string): Promise<void> {
  await request(`/api/watchlist/${id}`, 'DELETE');
}

export function setWatchlistPaused(id: string, paused: boolean): Promise<Watchlist> {
  return jsonRequest(`/api/watchlist/${id}`, 'PATCH', { paused });
}

export function testWebhook(webhook_url: string): Promise<{ ok: boolean; url: string }> {
  return post('/api/watchlist/test-webhook', { webhook_url });
}

export function getWatchlistAlerts(id: string): Promise<{ id: string; alerts: WatchlistAlert[] }> {
  return get(`/api/watchlist/${id}/alerts`);
}

