import { TestBed } from '@angular/core/testing';
import { vi } from 'vitest';

import { PwaService } from './pwa';

/** Lets the probe's fetch settle. */
const settle = () => new Promise((r) => setTimeout(r, 0));

describe('PwaService', () => {
  beforeEach(() => TestBed.configureTestingModule({}));
  afterEach(() => vi.restoreAllMocks());

  it('goes offline with the browser, and back once the server answers', async () => {
    const fetch = vi.spyOn(window, 'fetch').mockResolvedValue(new Response(null, { status: 200 }));
    const pwa = TestBed.inject(PwaService);
    const onLine = vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(false);
    window.dispatchEvent(new Event('offline'));
    expect(pwa.online()).toBe(false);
    onLine.mockReturnValue(true);
    window.dispatchEvent(new Event('online'));
    await settle();
    expect(fetch).toHaveBeenCalledWith(expect.stringContaining('ngsw-bypass'), { cache: 'no-store' });
    expect(pwa.online()).toBe(true);
  });

  it('checks the server when a request gets no answer while the browser says online', async () => {
    vi.spyOn(window, 'fetch').mockRejectedValue(new TypeError('Failed to fetch'));
    const pwa = TestBed.inject(PwaService);
    pwa.reportNoAnswer();
    await settle();
    expect(pwa.online()).toBe(false);
  });

  it('stays online when the web server answers (the API alone is down)', async () => {
    vi.spyOn(window, 'fetch').mockResolvedValue(new Response(null, { status: 404 }));
    const pwa = TestBed.inject(PwaService);
    pwa.reportNoAnswer();
    await settle();
    expect(pwa.online()).toBe(true);
  });

  it('keeps the install prompt for the app own button', async () => {
    const pwa = TestBed.inject(PwaService);
    expect(pwa.canInstall()).toBe(false);
    const prompt = vi.fn().mockResolvedValue(undefined);
    const event = Object.assign(new Event('beforeinstallprompt', { cancelable: true }), {
      prompt,
      userChoice: Promise.resolve({ outcome: 'accepted' as const }),
    });
    window.dispatchEvent(event);
    expect(event.defaultPrevented).toBe(true);
    expect(pwa.canInstall()).toBe(true);
    await expect(pwa.install()).resolves.toBe(true);
    expect(prompt).toHaveBeenCalledOnce();
    expect(pwa.canInstall()).toBe(false);
  });
});
