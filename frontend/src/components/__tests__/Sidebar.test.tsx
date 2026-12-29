import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { I18nProvider } from '@/lib/i18n';
import { MODULE_MAP, Sidebar, availableModules } from '../Sidebar';
import { IdleView } from '../views/IdleView';

afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
});

it('submits and remembers just the hostname when a URL is pasted in the sidebar', () => {
  localStorage.clear();
  const onScan = vi.fn();
  render(
    <I18nProvider>
      <Sidebar onScan={onScan} isRunning={false} isOpen onClose={() => {}} />
    </I18nProvider>,
  );
  const input = screen.getByRole('textbox');
  fireEvent.change(input, { target: { value: 'https://www.Example.test:8443/path?private=1' } });
  fireEvent.submit(input.closest('form')!);
  expect(onScan).toHaveBeenCalledWith('www.example.test', 'domain', MODULE_MAP.domain.filter(id => id !== 'censys'));
  expect(availableModules('ip')).toContain('censys');
  const recent = JSON.parse(localStorage.getItem('prism_recent_scans')!);
  expect(recent[0].target).toBe('www.example.test');
});

it('labels unavailable modules, excludes them from selections and keeps supported defaults intact', () => {
  expect(availableModules('username')).toEqual(MODULE_MAP.username);
  vi.stubGlobal('__PRISM_CONFIG__', { unavailableModules: ['maigret'] });
  const onScan = vi.fn();
  render(<I18nProvider><Sidebar onScan={onScan} isRunning={false} isOpen onClose={() => {}} /></I18nProvider>);
  fireEvent.click(screen.getByRole('button', { name: /Modules \(/ }));
  expect(screen.getByRole('button', { name: /Censys.*Unavailable/ }).hasAttribute('disabled')).toBe(true);
  fireEvent.click(screen.getByRole('button', { name: 'Username' }));
  const disabled = screen.getByRole('button', { name: /Maigret.*Unavailable/ });
  expect(disabled.hasAttribute('disabled')).toBe(true);
  expect(disabled.getAttribute('aria-pressed')).toBe('false');
  expect(screen.getByText('Modules (3/3)')).toBeTruthy();
  fireEvent.click(disabled);
  const input = screen.getByRole('textbox');
  fireEvent.change(input, { target: { value: 'sample_fixture' } });
  fireEvent.submit(input.closest('form')!);
  expect(onScan).toHaveBeenCalledWith('sample_fixture', 'username', ['blackbird', 'github', 'hudsonrock']);
});

it('keeps unavailable modules out of quick submissions and labels them on the home screen', () => {
  vi.stubGlobal('__PRISM_CONFIG__', { unavailableModules: ['maigret'] });
  const onScan = vi.fn();
  render(<I18nProvider><IdleView onTool={() => {}} onScan={onScan} /></I18nProvider>);
  expect(screen.getByText(/Maigret.*Unavailable/)).toBeTruthy();
  expect(screen.queryByText(/3000\+/)).toBeNull();
  const input = screen.getByRole('textbox');
  fireEvent.change(input, { target: { value: 'sample_fixture' } });
  fireEvent.submit(input.closest('form')!);
  expect(onScan).toHaveBeenCalledWith('sample_fixture', 'username', ['blackbird', 'github', 'hudsonrock']);
});
