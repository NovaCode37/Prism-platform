'use client';
import { useSyncExternalStore } from 'react';
import { Loader2, CheckCircle, XCircle, Github, Star, Terminal, Sun, Moon, Menu, Languages, Book, Eye, Puzzle, AlertCircle, Keyboard } from 'lucide-react';
import { useTheme } from '@/lib/useTheme';
import { useTranslations, SUPPORTED_LOCALES } from '@/lib/i18n';
import { Logo } from './Logo';
import type { ScanStatus, UsageData } from '@/lib/types';
import { PRISM_VERSION } from '@/lib/version';

interface Props {
  status: ScanStatus;
  usage: UsageData | null;
  onHome: () => void;
  onWatchlist: () => void;
  onMenuToggle: () => void;
  onShortcuts: () => void;
}

function subscribeToClock(onTick: () => void) {
  const iv = setInterval(onTick, 1000);
  return () => clearInterval(iv);
}

const readClock = () => Math.floor(Date.now() / 1000);
// The static export has no clock to read, so the first paint renders empty and hydration matches.
const readServerClock = () => null;

function useDateTime() {
  const seconds = useSyncExternalStore(subscribeToClock, readClock, readServerClock);
  if (seconds === null) return { date: '', time: '' };
  const now = new Date(seconds * 1000);
  return {
    date: now.toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' }),
    time: now.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit', second: '2-digit' }),
  };
}

export function Topbar({ status, usage, onHome, onWatchlist, onMenuToggle, onShortcuts }: Props) {
  const { date, time } = useDateTime();
  const { theme, toggleTheme } = useTheme();
  const { locale, setLocale, t } = useTranslations();

  return (
    <header className="h-12 flex items-center px-5 border-b border-border-1 bg-surface-1/80 backdrop-blur-sm sticky top-0 z-50">
      <button onClick={onMenuToggle} className="md:hidden text-text-3 hover:text-text-1 transition-colors p-1 -ml-1" aria-label={t('topbar.toggleMenu')}>
        <Menu size={18} />
      </button>

      <div className="flex items-center gap-2.5 shrink-0">
        <button onClick={onHome} className="flex items-center gap-2.5 cursor-pointer group">
          <Logo size={26} />
          <span className="font-brand text-[15px] tracking-tight text-text-1 group-hover:text-white transition-colors">
            PRISM
          </span>
        </button>
        <a
          href={`https://github.com/NovaCode37/Prism-platform/releases/tag/v${PRISM_VERSION}`}
          target="_blank"
          rel="noopener noreferrer"
          aria-label={`PRISM v${PRISM_VERSION} · GitHub`}
          className="text-[9px] font-bold tracking-widest px-1.5 py-0.5 rounded-full text-white hover:underline focus-visible:outline-2"
          style={{ background: 'linear-gradient(135deg,#4f8ef7,#7c5cfc)' }}
        >
          v{PRISM_VERSION}
        </a>
      </div>

      <div className="flex-1 flex items-center justify-center gap-4">
        <div className="hidden sm:flex items-center gap-1.5 text-[10px] text-text-2 uppercase tracking-widest">
          <Terminal size={10} />
          {t('topbar.tagline')}
        </div>
        <div className="w-px h-4 bg-border-1 hidden sm:block" />
        <div className="flex items-center gap-2 font-mono text-[10px] text-text-2">
          <span className="hidden md:block">{date}</span>
          <span className="text-text-1">{time}</span>
        </div>
      </div>

      <div className="flex items-center gap-3 shrink-0">
        {usage?.limit != null && usage.remaining != null && (
          <div className="flex items-center gap-1 text-text-3 p-1.5 text-[11px]">
              <span>{t('topbar.remainingScans')}:</span>
              <span className="text-text-1 font-mono">
                {usage.remaining}/{usage.limit}
              </span>
          </div>
        )}
        {status === 'running' && (
          <div className="flex items-center gap-1.5 text-yellow text-[11px] font-medium">
            <Loader2 size={12} className="spin" />
            {t('topbar.scanning')}
          </div>
        )}
        {status === 'completed' && (
          <div className="flex items-center gap-1.5 text-green text-[11px] font-medium">
            <CheckCircle size={12} />
            {t('topbar.complete')}
          </div>
        )}
        {status === 'failed' && (
          <div className="flex items-center gap-1.5 text-red text-[11px] font-medium">
            <XCircle size={12} />
            {t('topbar.failed')}
          </div>
        )}
        <div className="w-px h-4 bg-border-1" />
        <button
          onClick={onWatchlist}
          className="flex items-center gap-1 text-text-3 hover:text-text-1 transition-colors p-1.5 rounded-sm hover:bg-surface-2 text-[11px]"
          title={t('topbar.watchlists')}
          aria-label={t('topbar.watchlists')}
        >
          <Eye size={15} />
          <span className="hidden sm:inline">{t('topbar.watch')}</span>
        </button>
        <button
          onClick={() => {
            const idx = SUPPORTED_LOCALES.indexOf(locale);
            const next = SUPPORTED_LOCALES[(idx + 1) % SUPPORTED_LOCALES.length];
            setLocale(next);
          }}
          className="flex items-center gap-1 text-text-3 hover:text-text-1 transition-colors p-1.5 rounded-sm hover:bg-surface-2 text-[10px] font-bold uppercase tracking-wider"
          title={t('lang.label')}
          aria-label={t('topbar.toggleLanguage')}
        >
          <Languages size={13} />
          <span className="hidden sm:inline">{locale.toUpperCase()}</span>
        </button>
        <button
          onClick={onShortcuts}
          className="text-text-3 hover:text-text-1 transition-colors p-1.5 rounded-sm hover:bg-surface-2 hidden sm:flex"
          title={`${t('shortcuts.title')} (?)`}
          aria-label={t('shortcuts.title')}
        >
          <Keyboard size={15} />
        </button>
        <button
          onClick={toggleTheme}
          className="text-text-3 hover:text-text-1 transition-colors p-1.5 rounded-sm hover:bg-surface-2"
          title={`Switch to ${theme === 'dark' ? 'light' : 'dark'} theme (Alt+T)`}
          aria-label={t('topbar.toggleTheme')}
        >
          {theme === 'dark' ? <Sun size={15} /> : <Moon size={15} />}
        </button>
        <a
          href="https://addons.mozilla.org/en-US/firefox/addon/prism-osint/"
          target="_blank"
          rel="noopener noreferrer"
          className="flex items-center gap-1 text-text-3 hover:text-[#ff7139] transition-colors text-[11px]"
          title={t('topbar.getFirefoxExtension')}
          aria-label={t('topbar.getFirefoxExtension')}
        >
          <Puzzle size={15} />
          <span className="hidden sm:inline">{t('topbar.extension')}</span>
        </a>
        <a
          href="https://github.com/NovaCode37/Prism-platform#api"
          target="_blank"
          rel="noopener noreferrer"
          className="text-text-3 hover:text-text-1 transition-colors"
          title={t('topbar.apiDocs')}
          aria-label={t('topbar.apiDocs')}
        >
          <Book size={15} />
        </a>
        <a
          href="https://github.com/NovaCode37/Prism-platform/issues/new"
          target="_blank"
          rel="noopener noreferrer"
          className="flex items-center gap-1 text-text-3 hover:text-text-1 transition-colors text-[11px]"
          title={t('topbar.reportIssue')}
          aria-label={t('topbar.reportIssue')}
        >
          <AlertCircle size={15} />
          <span className="hidden sm:inline">{t('topbar.report')}</span>
        </a>
        <a
          href="https://github.com/NovaCode37/Prism-platform"
          target="_blank"
          rel="noopener noreferrer"
          className="flex items-center gap-1 text-text-3 hover:text-text-1 transition-colors text-[11px]"
          title={t('topbar.starOnGithub')}
          aria-label={t('topbar.starOnGithub')}
        >
          <Star size={15} />
          <span className="hidden sm:inline">{t('topbar.star')}</span>
        </a>
        <a
          href="https://github.com/NovaCode37/Prism-platform"
          target="_blank"
          rel="noopener noreferrer"
          className="text-text-3 hover:text-text-1 transition-colors"
          title={t('topbar.github')}
          aria-label={t('topbar.githubRepository')}
        >
          <Github size={15} />
        </a>
      </div>

    </header>
  );
}
