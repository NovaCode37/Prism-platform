import type { ScanType } from './types';

export function normalizeScanTarget(value: string, type?: ScanType): string {
  let normalized = value.trim();
  if (type === 'username') return normalized.replace(/^@/, '');
  if (normalized.startsWith('@')) return normalized;

  if (normalized.toLowerCase().startsWith('mailto:')) {
    normalized = normalized.slice(7).trim();
    const qIndex = normalized.indexOf('?');
    if (qIndex !== -1) {
      normalized = normalized.slice(0, qIndex).trim();
    }
  }

  if (normalized.includes('://') || normalized.startsWith('[')) {
    try {
      const url = new URL(normalized.startsWith('[') ? 'https://' + normalized : normalized);
      if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password ||
          normalized.includes('\\') || url.port === '0') return '';
      return url.hostname.replace(/^\[|\]$/g, '').replace(/\.+$/, '');
    } catch {
      return '';
    }
  }

  normalized = normalized.replace(/\/+$/, '');

  const portMatch = normalized.match(/^([^:]+):\d+$/);
  if (portMatch) {
    normalized = portMatch[1];
  }

  if (normalized.includes('.') && !normalized.includes('@') && !normalized.includes(':')) {
    normalized = normalized.replace(/\.+$/, '');
  }

  if (normalized.includes('@') && !normalized.startsWith('@')) {
    return normalized.toLowerCase();
  }

  if (normalized.includes('.') && !/\s/.test(normalized)) {
    return normalized.toLowerCase();
  }

  return normalized;
}

export function detectScanType(value: string): ScanType {
  const s = normalizeScanTarget(value);
  if (/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(s)) return 'email';
  if (s.includes(':')) {
    try {
      if (new URL('http://[' + s + ']/').hostname.startsWith('[')) return 'ip';
    } catch { /* Not an IPv6 literal. */ }
  }
  if (/^(\d{1,3}\.){3}\d{1,3}$/.test(s)) return 'ip';
  if (/^\+?[\d][\d\s().-]{6,}$/.test(s)) return 'phone';
  if (s.startsWith('@')) return 'username';
  if (s.toLowerCase().startsWith('mailto:')) return 'email';
  if (s.includes('.') && !/\s/.test(s)) return 'domain';
  return 'username';
}
