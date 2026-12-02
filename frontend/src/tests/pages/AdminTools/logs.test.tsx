/**
 * Logs Page Tests
 */

// Testing Library
import { beforeEach, describe, it, expect, vi } from 'vitest';
import userEvent from '@testing-library/user-event';

// Testing Utilities
import { authCtx } from '@/test-utils/authCtx';
import { render, screen, waitFor } from '@/test-utils';
import { globalAdminUser } from '@/test-utils';

// Components
import { buildTableFilters, fieldMap, Logs } from '@/components/Logs/Logs';
import { formatTimestamp } from '@/components/Logs/Logs';

// Context
import { useAuthContext } from '@/context';

//Mock hooks
vi.mock('@/context/AuthContext');

const sampleLogs = {
  count: 3,
  result: [
    {
      id: 0,
      event_type: 'USER ASSIGNED',
      created_at: '2023-10-01T12:00:00Z',
      result: 'success',
      payload: {
        user_performed_assignment: {
          full_name: 'Test Admin 1',
          email: 'admin@example.com'
        },
        user: {
          full_name: 'John Doe',
          email: 'JohnDoe@example.com',
          user_type: 'standard'
        },
        organization: {
          name: 'Test Org 1'
        },
        state: 'Florida',
        timestamp: '2023-10-01T12:00:00Z'
      }
    },
    {
      id: 1,
      event_type: 'USER UPDATED',
      created_at: '2023-10-02T12:00:00Z',
      result: 'success',
      payload: {
        user_performed_assignment: {
          full_name: 'Test Admin 2',
          email: 'admin@example.com'
        },
        user: {
          full_name: 'Jane Doe',
          email: 'JaneDoe@example.com',
          user_type: 'regionalAdmin'
        },
        organization: {
          name: 'Test Org 2'
        },
        state: 'Florida',
        timestamp: '2023-10-02T12:00:00Z'
      }
    },
    {
      id: 2,
      event_type: 'USER DELETED',
      created_at: '2023-10-03T12:00:00Z',
      result: 'success',
      payload: {
        user_performed_assignment: {
          full_name: 'Test Admin 3',
          email: 'admin@example.com'
        },
        user: {
          full_name: 'Bob Smith',
          email: 'BobSmith@example.com',
          user_type: 'globalAdmin'
        },
        organization: {
          name: 'Test Org 3'
        },
        state: 'Florida',
        timestamp: '2023-10-03T12:00:00Z'
      }
    }
  ]
};

const filteredLogs = {
  count: 1,
  result: [sampleLogs.result[0]]
};

const filteredAuthCtx = {
  ...authCtx,
  user: globalAdminUser,
  apiPost: vi.fn().mockResolvedValue(filteredLogs)
};

describe('Logs Page', () => {
  beforeEach(() => {
    vi.clearAllMocks();

    //Logs is only accessible to Global Admins
    const globalAdminAuthCtx = {
      ...authCtx,
      user: globalAdminUser,
      apiPost: vi.fn().mockResolvedValue(sampleLogs)
    };
    vi.mocked(useAuthContext).mockReturnValue(globalAdminAuthCtx);
  });
  describe('Renders Logs Page and Columns', () => {
    it('renders Logs page', async () => {
      render(<Logs />);

      const grid = await screen.findByRole('grid');
      expect(grid).toBeInTheDocument();
    });

    it('renders Event column', async () => {
      render(<Logs />);

      const eventColumn = await screen.findByText('Event');
      expect(eventColumn).toBeInTheDocument();
    });

    it('renders Acting User Name column', async () => {
      render(<Logs />);

      const actingUserNameColumn = await screen.findByText('Acting User Name');
      expect(actingUserNameColumn).toBeInTheDocument();
    });

    it('renders Acted-on User Name column', async () => {
      render(<Logs />);

      const actedOnUserNameColumn =
        await screen.findByText('Acted-on User Name');
      expect(actedOnUserNameColumn).toBeInTheDocument();
    });

    it('renders Organization column', async () => {
      render(<Logs />);

      const organizationColumn = await screen.findByText('Organization');
      expect(organizationColumn).toBeInTheDocument();
    });

    it('renders User Type column', async () => {
      render(<Logs />);

      const userTypeColumn = await screen.findByText('User Type');
      expect(userTypeColumn).toBeInTheDocument();
    });

    it('renders Timestamp column', async () => {
      render(<Logs />);

      const timestampColumn = await screen.findByText('Timestamp');
      expect(timestampColumn).toBeInTheDocument();
    });

    it('renders Result column', async () => {
      render(<Logs />);

      const resultColumn = await screen.findByText('Result');
      expect(resultColumn).toBeInTheDocument();
    });

    it('renders Payload column', async () => {
      render(<Logs />);

      const payloadColumn = await screen.findByText('Payload');
      expect(payloadColumn).toBeInTheDocument();
    });
  });

  describe('renders Logs data', async () => {
    it('renders Event data', async () => {
      render(<Logs />);
      const eventRow1 = await screen.findByText('USER ASSIGNED');
      expect(eventRow1).toBeInTheDocument();

      const eventRow2 = await screen.findByText('USER UPDATED');
      expect(eventRow2).toBeInTheDocument();

      const eventRow3 = await screen.findByText('USER DELETED');
      expect(eventRow3).toBeInTheDocument();
    });

    it('renders Acting User Name data', async () => {
      render(<Logs />);

      const actingUserNameRow1 = await screen.findByText(/Test Admin 1/i);
      expect(actingUserNameRow1).toBeInTheDocument();

      const actingUserNameRow2 = await screen.findByText(/Test Admin 2/i);
      expect(actingUserNameRow2).toBeInTheDocument();

      const actingUserNameRow3 = await screen.findByText(/Test Admin 3/i);
      expect(actingUserNameRow3).toBeInTheDocument();
    });

    it('renders Acted-on User Name data', async () => {
      render(<Logs />);

      const actedOnUserNameRow = await screen.findByText(/John Doe/i);
      expect(actedOnUserNameRow).toBeInTheDocument();
    });

    it('renders Organization data', async () => {
      render(<Logs />);

      const organizationRow = await screen.findByText('Test Org 1');
      expect(organizationRow).toBeInTheDocument();
    });

    it('renders User Type data', async () => {
      render(<Logs />);

      const userTypeRow = await screen.findByText('standard');
      expect(userTypeRow).toBeInTheDocument();
    });

    it('renders Timestamp data', async () => {
      render(<Logs />);

      const formattedTimestamp = formatTimestamp('2023-10-01T12:00:00Z');
      const timestampRow = await screen.findByText(formattedTimestamp || 'N/A');
      expect(timestampRow).toBeInTheDocument();
    });

    it('renders Result data', async () => {
      render(<Logs />);

      expect(await screen.findByTestId('result-0')).toBeInTheDocument();
      expect(await screen.findByTestId('result-1')).toBeInTheDocument();
      expect(await screen.findByTestId('result-2')).toBeInTheDocument();
    });

    it('renders Payload data', async () => {
      render(<Logs />);

      expect(await screen.findByTestId('payload-button-0')).toBeInTheDocument();
      expect(await screen.findByTestId('payload-button-1')).toBeInTheDocument();
      expect(await screen.findByTestId('payload-button-2')).toBeInTheDocument();
    });
  });

  describe('Does not render Export button', () => {
    it('does not render Export button', async () => {
      render(<Logs />);

      const exportButton = screen.queryByRole('button', {
        name: /export/i
      });
      expect(exportButton).not.toBeInTheDocument();
    });
  });

  describe('renders Modal on Payload button click', () => {
    it('renders Modal on Payload button click and displays key payload details in <pre>', async () => {
      render(<Logs />);

      const row1 = await screen.findByText('USER ASSIGNED');
      expect(row1).toBeInTheDocument();

      const row2 = await screen.findByText('USER UPDATED');
      expect(row2).toBeInTheDocument();

      const row3 = await screen.findByText('USER DELETED');
      expect(row3).toBeInTheDocument();

      expect(await screen.findByTestId('payload-button-0')).toBeInTheDocument();
      expect(await screen.findByTestId('payload-button-1')).toBeInTheDocument();
      expect(await screen.findByTestId('payload-button-2')).toBeInTheDocument();

      // Click the Payload button
      const user = userEvent.setup();
      await user.click(await screen.findByTestId('payload-button-0'));

      // Check that the Modal appears
      const modal = await screen.findByRole('dialog');
      expect(modal).toBeInTheDocument();

      // Check for Modal header
      expect(await screen.findByText(/Payload Details/i)).toBeInTheDocument();

      // Check that the payload details are displayed in <pre>
      const preElement = await screen.findByTestId('payload-pre');
      expect(preElement).toBeInTheDocument();
    });
  });

  describe('buildTableFilters helper', () => {
    it('should build table filters correctly', () => {
      expect(
        buildTableFilters(
          [
            {
              id: 1,
              field: 'event_type',
              operator: 'contains',
              value: 'Assigned'
            }
          ],
          fieldMap
        )
      ).toEqual({
        event_type: { value: 'Assigned', operator: 'contains' }
      });
    });

    it('uses an empty string when a filter value is undefined', () => {
      expect(
        buildTableFilters(
          [
            {
              id: 1,
              field: 'event_type',
              operator: 'contains',
              value: undefined
            }
          ],
          fieldMap
        )
      ).toEqual({
        event_type: { value: '', operator: 'contains' }
      });
    });

    it('uses an empty string when a filter value is null', () => {
      expect(
        buildTableFilters(
          [
            {
              id: 1,
              field: 'event_type',
              operator: 'contains',
              value: null
            }
          ],
          fieldMap
        )
      ).toEqual({
        event_type: { value: '', operator: 'contains' }
      });
    });
  });

  // Larger more comprehensive filtering tests for the Logs component.
  // They test the actual MUI component.
  // Need to be moved to integration or end-to-end tests (Playwright).
  describe('filtering', () => {
    it('renders filtered logs after entering value for Event column', async () => {
      const user = userEvent.setup();

      // Mock the API post calls for initial and filtered logs
      const apiPost = vi
        .fn()
        .mockResolvedValueOnce(sampleLogs)
        .mockResolvedValueOnce(filteredLogs);

      vi.mocked(useAuthContext).mockReturnValue({
        ...authCtx,
        user: globalAdminUser,
        apiPost
      } as any);

      render(<Logs />);

      // Confirm the initial logs are rendered
      const actingUserNameRow1 = await screen.findByText(/John Doe/i);
      expect(actingUserNameRow1).toBeInTheDocument();
      const actingUserNameRow2 = await screen.findByText(/Jane Doe/i);
      expect(actingUserNameRow2).toBeInTheDocument();
      const actingUserNameRow3 = await screen.findByText(/Bob Smith/i);
      expect(actingUserNameRow3).toBeInTheDocument();

      // Open the filter panel by clicking the Filters button
      await user.click(await screen.findByText(/Filters/i));

      // Get the filter panel element
      const filterPanel = document.querySelector('.MuiDataGrid-panelContent');
      expect(filterPanel).toBeInTheDocument();

      // Get the filter value input within the filter panel
      const filterValueInput = filterPanel?.querySelector<HTMLInputElement>(
        '.MuiDataGrid-filterFormValueInput input'
      );
      expect(filterValueInput).toBeInTheDocument();

      if (!filterValueInput) {
        throw new Error('Filter value input not found');
      }

      // Click on the filter value input and type the filter value
      await user.click(filterValueInput);
      await user.type(filterValueInput, 'Assigned');
      expect(filterValueInput).toHaveValue('Assigned');

      // Wait for the API post call to be made for the filtered logs
      await waitFor(() => {
        expect(apiPost).toHaveBeenCalledTimes(2);
      });

      // Confirm that the filtered logs are rendered correctly
      await waitFor(() => {
        expect(screen.queryByText(/John Doe/i)).toBeInTheDocument();
        expect(screen.queryByText(/Jane Doe/i)).not.toBeInTheDocument();
        expect(screen.queryByText(/Bob Smith/i)).not.toBeInTheDocument();
      });
    });
  });
});
