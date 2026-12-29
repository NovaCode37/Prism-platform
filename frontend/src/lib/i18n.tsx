'use client';
import { createContext, useContext, useEffect, useState, ReactNode, useCallback } from 'react';
import en from '@/messages/en.json';
import ru from '@/messages/ru.json';
import de from '@/messages/de.json';
import fr from '@/messages/fr.json';
import es from '@/messages/es.json';
import it from '@/messages/it.json';
import pt from '@/messages/pt.json';
import pl from '@/messages/pl.json';
import zh from '@/messages/zh.json';
import tr from '@/messages/tr.json';
import { makeLookup, type DeepPartial } from './i18n-lookup';

export type Locale = 'en' | 'ru' | 'de' | 'fr' | 'es' | 'it' | 'pt' | 'pl' | 'zh' | 'tr';
type Messages = typeof en;

const lookup = makeLookup(en);

const MESSAGES: Record<Locale, DeepPartial<Messages>> = {
  en,
  ru, de, fr, es, it, pt, pl, zh, tr,
};
export const SUPPORTED_LOCALES: Locale[] = ['en', 'ru', 'de', 'fr', 'es', 'it', 'pt', 'pl', 'zh', 'tr'];
export const STORAGE_KEY = 'prism_locale';

interface I18nContextValue {
  locale: Locale;
  setLocale: (l: Locale) => void;
  t: (key: string) => string;
}

const I18nContext = createContext<I18nContextValue | null>(null);

export function I18nProvider({ children }: { children: ReactNode }) {
  const [locale, setLocaleState] = useState<Locale>(() => {
    try {
      const stored = localStorage.getItem(STORAGE_KEY) as Locale | null;
      if (stored && SUPPORTED_LOCALES.includes(stored)) return stored;
    } catch {}
    const lang = typeof navigator === 'undefined' ? '' : navigator.language?.toLowerCase().split('-')[0];
    return SUPPORTED_LOCALES.find(option => option === lang) ?? 'en';
  });

  useEffect(() => {
    document.documentElement.lang = locale;
  }, [locale]);

  const setLocale = useCallback((l: Locale) => {
    setLocaleState(l);
    document.documentElement.lang = l;
    try { localStorage.setItem(STORAGE_KEY, l); } catch {}
  }, []);

  const t = useCallback((key: string) => lookup(MESSAGES[locale], key), [locale]);

  return (
    <I18nContext.Provider value={{ locale, setLocale, t }}>
      {children}
    </I18nContext.Provider>
  );
}

export function useTranslations() {
  const ctx = useContext(I18nContext);
  if (!ctx) {
    return { locale: 'en' as Locale, setLocale: () => {}, t: (key: string) => key };
  }
  return ctx;
}
