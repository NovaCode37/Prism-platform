import { fireEvent, render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { I18nProvider } from '@/lib/i18n';
import { MODULE_MAP, Sidebar } from '../Sidebar';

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
  expect(onScan).toHaveBeenCalledWith('www.example.test', 'domain', MODULE_MAP.domain);
  const recent = JSON.parse(localStorage.getItem('prism_recent_scans')!);
  expect(recent[0].target).toBe('www.example.test');
});
