// React
import React from 'react';

// Testing Library
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { waitFor, act } from '@testing-library/react';

// Testing Utilities
import { render } from '@/test-utils/test-utils';

// Constants
import { ENDPOINTS } from '@/constants/endpoints';

// Pages
import { RegionUsers } from '@/pages/UserRegistration/RegionUsers';

// Types
import { User } from '@/types';

const REGISTRATION_USERS_REFRESH_INTERVAL_MS = 60_000;

vi.mock('@mui/x-data-grid', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@mui/x-data-grid')>();
  return {
    ...actual,
    DataGrid: ({
      rows = [],
      columns = []
    }: {
      rows?: Array<Record<string, unknown>>;
      columns?: Array<{
        field?: string;
        renderCell?: (params: {
          row: Record<string, unknown>;
        }) => React.ReactNode;
      }>;
    }) => (
      <div data-testid="data-grid">
        {rows.map((row) => {
          const statusCol = columns.find((col) => col.field === 'status');
          if (!statusCol?.renderCell) {
            return null;
          }
          return (
            <div key={String(row.id)} data-testid={`row-${row.id}`}>
              {statusCol.renderCell({ row })}
            </div>
          );
        })}
      </div>
    ),
    useGridApiRef: () => ({ current: { updateRows: vi.fn() } }),
    GridToolbar: () => null
  };
});

vi.mock('@/components/Metrics/Widgets/ExportCustomerMetricsButton', () => ({
  ExportCustomerMetricsButton: () => null
}));

vi.mock('@/hooks/useUserLevel', () => ({
  useUserLevel: () => ({ formattedUserType: 'standard' })
}));

vi.mock('@/utils/transformTableData', async (importOriginal) => {
  const actual =
    await importOriginal<typeof import('@/utils/transformTableData')>();
  return {
    ...actual,
    transformUserData: (rows: unknown[]) => rows
  };
});

vi.mock('@/pages/UserRegistration/OrganizationSelector', () => ({
  OrganizationSelector: ({ onSelectionChange }: any) => (
    <div data-testid="organization-selector">
      <button
        onClick={() => onSelectionChange({ id: 'org-1', name: 'Virginia Org' })}
      >
        Select organization
      </button>
    </div>
  )
}));

const getUsersURL = `${ENDPOINTS.USERS_V2}?invite_pending=`;

describe('RegionUsers', () => {
  const apiGet = vi.fn();
  const apiPost = vi.fn();
  const apiDelete = vi.fn();

  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    apiGet.mockResolvedValue([]);
    Object.defineProperty(document, 'hidden', {
      configurable: true,
      value: false
    });
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.clearAllMocks();
  });

  it('makes two requests on initial load — one pending, one current', async () => {
    render(<RegionUsers />, {
      authContext: { apiGet, apiPost, apiDelete }
    });

    await waitFor(() => {
      expect(apiGet).toHaveBeenCalledWith(`${getUsersURL}true`);
      expect(apiGet).toHaveBeenCalledWith(`${getUsersURL}false`);
    });

    expect(apiGet.mock.calls.length).toBe(2);
  });

  it('refetches both lists every 30 seconds', async () => {
    render(<RegionUsers />, {
      authContext: { apiGet, apiPost, apiDelete }
    });

    await waitFor(() => {
      expect(apiGet.mock.calls.length).toBe(2);
    });

    await act(async () => {
      vi.advanceTimersByTime(REGISTRATION_USERS_REFRESH_INTERVAL_MS);
    });

    await waitFor(() => {
      expect(apiGet.mock.calls.length).toBe(4);
    });

    expect(apiGet.mock.calls[2]).toEqual([`${getUsersURL}true`]);
    expect(apiGet.mock.calls[3]).toEqual([`${getUsersURL}false`]);

    await act(async () => {
      vi.advanceTimersByTime(REGISTRATION_USERS_REFRESH_INTERVAL_MS);
    });

    await waitFor(() => {
      expect(apiGet.mock.calls.length).toBe(6);
    });
  });

  it('does not poll while the approve org dialog is open', async () => {
    const pendingUser = {
      id: 'user-1',
      full_name: 'Pending User',
      email: 'pending@example.com',
      region_id: 'region-1',
      roles: []
    };

    apiGet.mockImplementation((url: string) => {
      if (url === `${getUsersURL}true`) {
        return Promise.resolve([pendingUser]);
      }
      return Promise.resolve([]);
    });

    const { getByRole } = render(<RegionUsers />, {
      authContext: { apiGet, apiPost, apiDelete }
    });

    await waitFor(() => {
      expect(
        getByRole('button', { name: /Approve User: Pending User/i })
      ).toBeInTheDocument();
    });

    await waitFor(() => {
      expect(apiGet.mock.calls.length).toBe(2);
    });

    getByRole('button', { name: /Approve User: Pending User/i }).click();

    await waitFor(() => {
      expect(
        document.querySelector('[data-testid="organization-selector"]')
      ).toBeInTheDocument();
    });

    const callsWithDialogOpen = apiGet.mock.calls.length;

    await act(async () => {
      vi.advanceTimersByTime(REGISTRATION_USERS_REFRESH_INTERVAL_MS);
    });

    expect(apiGet.mock.calls.length).toBe(callsWithDialogOpen);
  });

  it('does not poll while the deny dialog is open', async () => {
    const pendingUser = {
      id: 'user-1',
      full_name: 'Pending User',
      email: 'pending@example.com',
      region_id: 'region-1',
      roles: []
    };

    apiGet.mockImplementation((url: string) => {
      if (url === `${getUsersURL}true`) {
        return Promise.resolve([pendingUser]);
      }
      return Promise.resolve([]);
    });

    const { getByRole } = render(<RegionUsers />, {
      authContext: { apiGet, apiPost, apiDelete }
    });

    await waitFor(() => {
      expect(
        getByRole('button', { name: /Deny User: Pending User/i })
      ).toBeInTheDocument();
    });

    const callsBeforeDialog = apiGet.mock.calls.length;

    getByRole('button', { name: /Deny User: Pending User/i }).click();

    await waitFor(() => {
      expect(
        getByRole('dialog', { name: /Are you sure/i })
      ).toBeInTheDocument();
    });

    await act(async () => {
      vi.advanceTimersByTime(REGISTRATION_USERS_REFRESH_INTERVAL_MS);
    });

    expect(apiGet.mock.calls.length).toBe(callsBeforeDialog);
  });

  it('does not poll while the tab is hidden', async () => {
    render(<RegionUsers />, {
      authContext: { apiGet, apiPost, apiDelete }
    });

    await waitFor(() => {
      expect(apiGet.mock.calls.length).toBe(2);
    });

    Object.defineProperty(document, 'hidden', {
      configurable: true,
      value: true
    });

    await act(async () => {
      vi.advanceTimersByTime(REGISTRATION_USERS_REFRESH_INTERVAL_MS);
    });

    expect(apiGet.mock.calls.length).toBe(2);
  });

  it('refreshes when the tab becomes visible again', async () => {
    render(<RegionUsers />, {
      authContext: { apiGet, apiPost, apiDelete }
    });

    await waitFor(() => {
      expect(apiGet.mock.calls.length).toBe(2);
    });

    Object.defineProperty(document, 'hidden', {
      configurable: true,
      value: true
    });

    await act(async () => {
      document.dispatchEvent(new Event('visibilitychange'));
    });

    // No refresh while hidden
    expect(apiGet.mock.calls.length).toBe(2);

    Object.defineProperty(document, 'hidden', {
      configurable: true,
      value: false
    });

    await act(async () => {
      document.dispatchEvent(new Event('visibilitychange'));
    });

    await waitFor(() => {
      expect(apiGet.mock.calls.length).toBe(4);
    });

    expect(apiGet.mock.calls[2]).toEqual([`${getUsersURL}true`]);
    expect(apiGet.mock.calls[3]).toEqual([`${getUsersURL}false`]);
  });

  it('skips a refresh when one is already in flight', async () => {
    let pendingResolve: (value: User[]) => void;
    let callCount = 0;

    apiGet.mockImplementation((url: string) => {
      if (url === `${getUsersURL}true`) {
        callCount++;
        if (callCount === 1) {
          // First pending call: hang until we resolve manually
          return new Promise<User[]>((resolve) => {
            pendingResolve = resolve;
          });
        }
        return Promise.resolve([]);
      }
      return Promise.resolve([]);
    });

    render(<RegionUsers />, {
      authContext: { apiGet, apiPost, apiDelete }
    });

    // Initial load fires: pending call is hanging, current call resolved
    await waitFor(() => {
      expect(apiGet).toHaveBeenCalledWith(`${getUsersURL}true`);
      expect(apiGet).toHaveBeenCalledWith(`${getUsersURL}false`);
    });
    expect(apiGet.mock.calls.length).toBe(2);

    // Timer fires while initial refresh is still in flight
    await act(async () => {
      vi.advanceTimersByTime(REGISTRATION_USERS_REFRESH_INTERVAL_MS);
    });

    // No additional calls — the in-flight guard blocked the timer refresh
    expect(apiGet.mock.calls.length).toBe(2);

    // Resolve the hanging request so the guard clears
    await act(async () => {
      pendingResolve!([]);
    });

    // Next timer tick should now go through
    await act(async () => {
      vi.advanceTimersByTime(REGISTRATION_USERS_REFRESH_INTERVAL_MS);
    });

    await waitFor(() => {
      expect(apiGet.mock.calls.length).toBe(4);
    });
  });

  it('renders a Refresh button with an accessible label', async () => {
    const { getByRole } = render(<RegionUsers />, {
      authContext: { apiGet, apiPost, apiDelete }
    });

    await waitFor(() => {
      expect(apiGet.mock.calls.length).toBe(2);
    });

    const btn = getByRole('button', { name: /Refresh user lists/i });
    expect(btn).toBeInTheDocument();
    expect(btn).toBeEnabled();
  });

  it('disables the Refresh button while a refresh is in flight', async () => {
    apiGet.mockImplementation(() => new Promise<User[]>(() => {}));

    const { getByRole } = render(<RegionUsers />, {
      authContext: { apiGet, apiPost, apiDelete }
    });

    await waitFor(() => {
      expect(apiGet.mock.calls.length).toBe(2);
    });

    const btn = getByRole('button', { name: /Refresh user lists/i });
    expect(btn).toBeDisabled();
  });

  it('triggers a refresh and resets the polling timer on manual click', async () => {
    render(<RegionUsers />, {
      authContext: { apiGet, apiPost, apiDelete }
    });

    await waitFor(() => {
      expect(apiGet.mock.calls.length).toBe(2);
    });

    const btn = document.querySelector(
      'button[aria-label="Refresh user lists"]'
    ) as HTMLButtonElement;

    // Advance halfway through the interval
    await act(async () => {
      vi.advanceTimersByTime(REGISTRATION_USERS_REFRESH_INTERVAL_MS / 2);
    });

    // Click Refresh — should trigger a new refresh
    await act(async () => {
      btn.click();
    });

    await waitFor(() => {
      expect(apiGet.mock.calls.length).toBe(4);
    });

    // The timer should have reset. Advancing the remaining half should NOT
    // trigger another refresh (the full interval must elapse from the reset).
    await act(async () => {
      vi.advanceTimersByTime(REGISTRATION_USERS_REFRESH_INTERVAL_MS / 2);
    });

    expect(apiGet.mock.calls.length).toBe(4);

    // Advancing the other half should trigger the next poll
    await act(async () => {
      vi.advanceTimersByTime(REGISTRATION_USERS_REFRESH_INTERVAL_MS / 2);
    });

    await waitFor(() => {
      expect(apiGet.mock.calls.length).toBe(6);
    });
  });

  it('unmounts cleanly while requests are in flight', async () => {
    apiGet.mockImplementation(() => new Promise<User[]>(() => {}));

    const { unmount } = render(<RegionUsers />, {
      authContext: { apiGet, apiPost, apiDelete }
    });

    await waitFor(() => {
      expect(apiGet.mock.calls.length).toBe(2);
    });

    // Unmount while requests are still pending — should not throw.
    unmount();
  });

  it('shows a per-table error when one request fails and the other succeeds', async () => {
    // fetchPendingUsers re-throws after setting state, producing an
    // unhandled rejection from the initial-load effect.
    const spy = vi.spyOn(console, 'error').mockImplementation(() => {});
    const suppress = (e: PromiseRejectionEvent) => e.preventDefault();
    window.addEventListener('unhandledrejection', suppress);
    const processSuppressor = () => {};
    process.on('unhandledRejection', processSuppressor);

    apiGet.mockImplementation((url: string) => {
      if (url === `${getUsersURL}true`) {
        return Promise.reject(new Error('Pending fetch failed'));
      }
      return Promise.resolve([]);
    });

    const { queryByText } = render(<RegionUsers />, {
      authContext: { apiGet, apiPost, apiDelete }
    });

    await waitFor(() => {
      expect(apiGet.mock.calls.length).toBe(2);
    });

    await waitFor(() => {
      expect(queryByText(/Pending fetch failed/)).toBeInTheDocument();
    });

    // Current-users error should not be set
    expect(queryByText(/Error retrieving current users/)).toBeNull();

    window.removeEventListener('unhandledrejection', suppress);
    process.removeListener('unhandledRejection', processSuppressor);
    spy.mockRestore();
  });

  it('completes approval with one request containing state and organization', async () => {
    const pendingUser = {
      id: 'user-1',
      full_name: 'Pending User',
      email: 'pending@example.com',
      state: 'Virginia',
      region_id: '3',
      user_type: 'standard',
      roles: []
    };
    apiGet.mockImplementation((url: string) =>
      Promise.resolve(url === `${getUsersURL}true` ? [pendingUser] : [])
    );
    apiPost.mockResolvedValue({
      status_code: 200,
      body: 'User registration approved.',
      email_sent: false
    });

    const { getByRole } = render(<RegionUsers />, {
      authContext: { apiGet, apiPost, apiDelete }
    });

    await waitFor(() => {
      expect(
        getByRole('button', { name: /Approve User: Pending User/i })
      ).toBeInTheDocument();
    });

    getByRole('button', { name: /Approve User: Pending User/i }).click();
    await waitFor(() => {
      expect(
        getByRole('button', { name: /Select organization/i })
      ).toBeInTheDocument();
    });
    getByRole('button', { name: /Select organization/i }).click();
    await waitFor(() => {
      expect(getByRole('button', { name: 'Confirm' })).toBeEnabled();
    });
    getByRole('button', { name: 'Confirm' }).click();

    await waitFor(() => {
      expect(apiPost).toHaveBeenCalledWith(
        ENDPOINTS.USERS_REGISTER_APPROVE.replace('{user_id}', 'user-1'),
        {
          body: {
            state: 'Virginia',
            organization_id: 'org-1'
          }
        }
      );
    });

    await waitFor(() => {
      expect(getByRole('dialog', { name: /Success/i })).toHaveTextContent(
        'The approval email could not be sent. Check the network tab for details.'
      );
    });
  });
});
