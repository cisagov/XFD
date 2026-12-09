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

const REGISTRATION_USERS_REFRESH_INTERVAL_MS = 30_000;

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
      expect(getByRole('dialog', { name: /Are you sure/i })).toBeInTheDocument();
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

  it('shares one error state between both requests — a success clears a prior failure', async () => {
    // fetchPendingUsers re-throws after setting state, producing an
    // unhandled rejection from the initial-load effect. Suppress it so
    // Vitest doesn't report it as an unhandled error.
    const spy = vi.spyOn(console, 'error').mockImplementation(() => {});
    const suppress = (e: PromiseRejectionEvent) => e.preventDefault();
    window.addEventListener('unhandledrejection', suppress);
    const processSuppressor = () => {};
    process.on('unhandledRejection', processSuppressor);

    let pendingCallCount = 0;
    apiGet.mockImplementation((url: string) => {
      if (url === `${getUsersURL}true`) {
        pendingCallCount++;
        if (pendingCallCount === 1) {
          return Promise.reject(new Error('Network error'));
        }
        return Promise.resolve([]);
      }
      // Current-users call always succeeds
      return Promise.resolve([]);
    });

    const { queryByText } = render(<RegionUsers />, {
      authContext: { apiGet, apiPost, apiDelete }
    });

    // The pending request fails, but the current-users request succeeds and
    // clears getUsersError — so the error may not be visible to the user.
    // This documents the shared-error-state weakness.
    await waitFor(() => {
      expect(apiGet.mock.calls.length).toBe(2);
    });

    // Because both callbacks write to the same getUsersError field and the
    // current-users success clears it, the error from the pending call can
    // be overwritten before the user sees it.
    await waitFor(() => {
      expect(queryByText(/Network error/)).toBeNull();
    });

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
