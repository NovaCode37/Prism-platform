import { fireEvent, render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { I18nProvider } from '@/lib/i18n';
import { ScanComparison } from '../ScanComparison';

it('allows returning from an incomplete comparison without rendering missing results', async () => {
  const fetch = vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(Response.json({ status: 'running' }))
    .mockResolvedValueOnce(Response.json({ status: 'completed', results: {} }));
  const onBack = vi.fn();
  try {
    render(
      <I18nProvider>
        <ScanComparison scanIdA="a" scanIdB="b" onBack={onBack} />
      </I18nProvider>,
    );
    expect(await screen.findByText('Failed to load one or both scans')).toBeTruthy();
    fireEvent.click(screen.getByRole('button'));
    expect(onBack).toHaveBeenCalledOnce();
  } finally {
    fetch.mockRestore();
  }
});
