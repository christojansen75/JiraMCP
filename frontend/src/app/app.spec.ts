import { provideHttpClient } from '@angular/common/http';
import {
  HttpTestingController,
  provideHttpClientTesting,
} from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { App } from './app';
import { routes } from './app.routes';

describe('App shell', () => {
  let http: HttpTestingController;

  beforeEach(async () => {
    localStorage.clear();
    await TestBed.configureTestingModule({
      imports: [App],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter(routes),
      ],
    }).compileComponents();
    http = TestBed.inject(HttpTestingController);
  });

  afterEach(() => localStorage.clear());

  it('asks the backend for health on startup', () => {
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();

    const request = http.expectOne('/api/health');
    expect(request.request.method).toBe('GET');
    expect(fixture.componentInstance).toBeTruthy();
  });

  it('surfaces a connection failure instead of rendering an empty dashboard', async () => {
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();

    http.expectOne('/api/health').flush('nope', {
      status: 500,
      statusText: 'Server Error',
    });
    await fixture.whenStable();
    fixture.detectChanges();

    const banner = (fixture.nativeElement as HTMLElement).querySelector('.banner');
    expect(banner?.textContent).toContain('Not connected');
  });

  it('loads sprints once health reports a default board', async () => {
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();

    http.expectOne('/api/health').flush({
      ok: true,
      user: 'Demo Lead',
      jira_base_url: 'https://x',
      confluence_base_url: 'https://x/wiki',
      deployment: 'cloud',
      defaults: { project_key: 'SCRUM', board_id: 4, space_key: 'TEAM' },
      dor_labels: ['DOR'],
      dod_labels: ['DOD'],
      cache: { entries: 0, live: 0, ttl_seconds: 120 },
    });
    await fixture.whenStable();

    http.expectOne((r) => r.url === '/api/boards').flush([]);
    const sprints = http.expectOne((r) => r.url === '/api/sprints');
    expect(sprints.request.params.get('board_id')).toBe('4');
  });
});
