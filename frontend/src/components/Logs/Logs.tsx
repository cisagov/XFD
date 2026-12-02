// React
import React, { FC, useCallback, useEffect, useRef, useState } from 'react';

// Date utilities
import { toZonedTime } from 'date-fns-tz';
import { format, parseISO } from 'date-fns';

// MUI
import Alert from '@mui/material/Alert';
import Box from '@mui/material/Box';
import Dialog from '@mui/material/Dialog';
import DialogContent from '@mui/material/DialogContent';
import DialogTitle from '@mui/material/DialogTitle';
import IconButton from '@mui/material/IconButton';
import Paper from '@mui/material/Paper';
import OpenInNewIcon from '@mui/icons-material/OpenInNew';
import CancelIcon from '@mui/icons-material/Cancel';
import CheckCircleIcon from '@mui/icons-material/CheckCircle';
import type {
  GridColDef,
  GridFilterItem,
  GridFilterModel,
  GridPaginationModel,
  GridRenderEditCellParams
} from '@mui/x-data-grid';

// Components
import CustomDataGrid from '../DataGrid/CustomDataGrid';
import CustomToolbar from '@/components/DataGrid/CustomToolbar';

// Context
import { useAuthContext } from '@/context';

// Constants & Utils
import { ENDPOINTS } from '@/constants/endpoints';
import {
  DATA_GRID_PAGE_SIZE_OPTIONS,
  DEFAULT_DATA_GRID_PAGE_SIZE,
  SERVER_FILTER_DEBOUNCE_MS
} from '@/constants/dataGrid';
import { logger } from '@/utils/logger';
import { textFilterOperators } from '@/utils/transformTableData';
import { cleanFilterModelItems, isFilterModelEmpty } from '@/utils/tableUtils';

interface LogsProps {}

interface LogDetails {
  id?: number;
  created_at: string;
  event_type: string;
  result: string;
  payload: any;
}

export const formatTimestamp = (timestamp: string): string | null => {
  if (!timestamp) return 'N/A';
  try {
    const utcDate = parseISO(timestamp);
    const timeZone = Intl.DateTimeFormat().resolvedOptions().timeZone;
    const zonedDate = toZonedTime(utcDate, timeZone);
    return format(zonedDate, 'MM/dd/yyyy hh:mm a');
  } catch (error) {
    logger.error('Logs.formatTimestamp: Date parse failed', {
      error,
      timestamp
    });
    return null;
  }
};

export const buildTableFilters = (
  filters: Array<GridFilterItem>,
  fieldMap: Record<string, string>
) => {
  return filters.reduce(
    (acc, cur) => {
      const field = fieldMap[cur.field] || cur.field;
      let value = cur.value;

      // Convert local time to UTC ISO string for timestamp filter
      if (field === 'timestamp' && typeof value === 'string' && value) {
        const localDate = new Date(value);
        value = localDate.toISOString().slice(0, 16);
      }

      acc[field] = { value: value ?? '', operator: cur.operator };
      return acc;
    },
    {} as { [key: string]: { value: any; operator: any } }
  );
};

export const Logs: FC<LogsProps> = () => {
  const { apiPost } = useAuthContext();
  const [filters, setFilters] = useState<Array<GridFilterItem>>([]);
  const filterTimerRef = useRef<number | null>(null);
  const [filterModel, setFilterModel] = useState<GridFilterModel>({
    items: []
  });
  const [hasActiveFilters, setHasActiveFilters] = useState(false);
  const [isLoading, setIsLoading] = useState(false);
  const [loadingError, setLoadingError] = useState(false);
  const [paginationModel, setPaginationModel] = useState<GridPaginationModel>({
    page: 0,
    pageSize: DEFAULT_DATA_GRID_PAGE_SIZE
  });
  const [openDialog, setOpenDialog] = useState(false);
  const [dialogDetails, setDialogDetails] = useState<LogDetails | null>(null);
  const [logs, setLogs] = useState<{
    count: number;
    result: LogDetails[];
  }>({
    count: 0,
    result: []
  });

  const fetchLogs = useCallback(async () => {
    const fieldMap: Record<string, string> = {
      event_type: 'event_type',
      acting_user_name: 'payload.user_performed_assignment.full_name',
      acting_user_email: 'payload.user_performed_assignment.email',
      acted_on_user_name: 'payload.user.full_name',
      acted_on_user_email: 'payload.user.email',
      organization: 'payload.organization.name',
      region: 'payload.user_performed_assignment.region_id',
      role: 'payload.role',
      state: 'payload.state',
      user_type: 'payload.user.user_type',
      created_at: 'timestamp',
      result: 'result'
    };

    const tableFilters = buildTableFilters(filters, fieldMap);

    setIsLoading(true);
    setLoadingError(false);
    try {
      const endpoint = ENDPOINTS.LOGS_FILTERED_SEARCH;
      const body = {
        page: paginationModel.page + 1,
        page_size: paginationModel.pageSize,
        filters: tableFilters
      };
      const results = await apiPost<{ count: number; result: LogDetails[] }>(
        endpoint,
        { body }
      );

      if (!results || !Array.isArray(results.result)) {
        logger.error('Logs.fetchLogs: Invalid response format', {
          endpoint,
          results
        });
        setLoadingError(true);
        return;
      }

      const rowsWithId = results.result.map(
        (log: LogDetails, index: number) => ({
          ...log,
          id: index
        })
      );

      setLogs({ count: results.count, result: rowsWithId });
    } catch (e) {
      logger.error('Logs.fetchLogs: Fetch failed', {
        error: e,
        endpoint: ENDPOINTS.LOGS_FILTERED_SEARCH
      });
      setLoadingError(true);
    } finally {
      setIsLoading(false);
    }
  }, [apiPost, filters, paginationModel.page, paginationModel.pageSize]);

  useEffect(() => {
    fetchLogs();
  }, [fetchLogs]);

  useEffect(() => {
    return () => {
      if (filterTimerRef.current) {
        clearTimeout(filterTimerRef.current);
        filterTimerRef.current = null;
      }
    };
  }, []);

  const logCols: GridColDef[] = [
    {
      field: 'event_type',
      headerName: 'Event',
      minWidth: 100,
      flex: 1.25,
      filterOperators: textFilterOperators,
      renderCell: (cellValues: GridRenderEditCellParams) => {
        return (
          <Box
            component={'span'}
            aria-label={`Event Type for Log ${cellValues.row.id}: ${cellValues.row.event_type}`}
          >
            {cellValues.row.event_type}
          </Box>
        );
      }
    },
    {
      field: 'acting_user_name',
      headerName: 'Acting User Name',
      minWidth: 100,
      flex: 1.5,
      filterOperators: textFilterOperators,
      renderCell: (cellValues: GridRenderEditCellParams) => {
        const p =
          cellValues.row.payload?.user_performed_assignment ||
          cellValues.row.payload?.user_performed_removal ||
          cellValues.row.payload?.user_performed_approval ||
          cellValues.row.payload?.user_performed_invite;
        return (
          <Box
            component={'span'}
            aria-label={`Acting User Name for Log ${cellValues.row.id}: ${p?.full_name || 'N/A'}`}
          >
            {p?.full_name || 'N/A'}
          </Box>
        );
      }
    },
    {
      field: 'acting_user_email',
      headerName: 'Acting User Email',
      minWidth: 100,
      flex: 1.5,
      filterOperators: textFilterOperators,
      renderCell: (cellValues: GridRenderEditCellParams) => {
        const p =
          cellValues.row.payload?.user_performed_assignment ||
          cellValues.row.payload?.user_performed_removal ||
          cellValues.row.payload?.user_performed_approval ||
          cellValues.row.payload?.user_performed_invite;
        return (
          <Box
            component={'span'}
            aria-label={`Acting User Email for Log ${cellValues.row.id}: ${p?.email || 'N/A'}`}
          >
            {p?.email || 'N/A'}
          </Box>
        );
      }
    },
    {
      field: 'acted_on_user_name',
      headerName: 'Acted-on User Name',
      minWidth: 100,
      flex: 1.5,
      filterOperators: textFilterOperators,
      renderCell: (cellValues: GridRenderEditCellParams) => {
        const u =
          cellValues.row.payload?.user ||
          cellValues.row.payload?.removal_result?.role_deleted?.user ||
          cellValues.row.payload?.removal_result?.user_deleted ||
          cellValues.row.payload?.user_to_approve ||
          cellValues.row.payload?.approval_results?.role_deleted?.user;
        return (
          <Box
            component={'span'}
            aria-label={`Acted-On User Name for Log ${cellValues.row.id}: ${u?.full_name || 'N/A'}`}
          >
            {u?.full_name || 'N/A'}
          </Box>
        );
      }
    },
    {
      field: 'acted_on_user_email',
      headerName: 'Acted-on User Email',
      minWidth: 100,
      flex: 1.5,
      filterOperators: textFilterOperators,
      renderCell: (cellValues: GridRenderEditCellParams) => {
        const u =
          cellValues.row.payload?.user ||
          cellValues.row.payload?.removal_result?.role_deleted?.user ||
          cellValues.row.payload?.removal_result?.user_deleted ||
          cellValues.row.payload?.user_to_approve ||
          cellValues.row.payload?.approval_results?.role_deleted?.user;
        return (
          <Box
            component={'span'}
            aria-label={`Acted-On User Email for Log ${cellValues.row.id}: ${u?.email || 'N/A'}`}
          >
            {u?.email || 'N/A'}
          </Box>
        );
      }
    },
    {
      field: 'organization',
      headerName: 'Organization',
      minWidth: 100,
      flex: 1,
      filterOperators: textFilterOperators,
      renderCell: (cellValues: GridRenderEditCellParams) => {
        return (
          <Box
            component={'span'}
            aria-label={`Organization for Log ${cellValues.row.id}: ${
              cellValues.row.payload?.organization?.name ||
              cellValues.row.payload?.from_organization?.name ||
              cellValues.row.payload?.removal_result?.user_deleted
                ?.organization ||
              cellValues.row.payload?.removal_result?.role_deleted?.user
                ?.organization ||
              cellValues.row.payload?.user?.organization ||
              cellValues.row.payload?.user_to_approve?.organization ||
              'N/A'
            }`}
          >
            {cellValues.row.payload?.organization?.name ||
              cellValues.row.payload?.from_organization?.name ||
              cellValues.row.payload?.removal_result?.user_deleted
                ?.organization ||
              cellValues.row.payload?.removal_result?.role_deleted?.user
                ?.organization ||
              cellValues.row.payload?.user?.organization ||
              cellValues.row.payload?.user_to_approve?.organization ||
              'N/A'}
          </Box>
        );
      }
    },
    {
      field: 'region',
      headerName: 'Region',
      minWidth: 100,
      flex: 0.75,
      filterOperators: textFilterOperators,
      renderCell: (cellValues: GridRenderEditCellParams) => {
        return (
          <Box
            component={'span'}
            aria-label={`Region for Log ${cellValues.row.id}: ${cellValues.row.payload?.user_performed_assignment?.region_id || cellValues.row.payload?.user_performed_removal?.region_id || cellValues.row.payload?.user_performed_approval?.region_id || cellValues.row.payload?.user_performed_invite?.region_id || 'N/A'}`}
          >
            {cellValues.row.payload?.user_performed_assignment?.region_id ||
              cellValues.row.payload?.user_performed_removal?.region_id ||
              cellValues.row.payload?.user_performed_approval?.region_id ||
              cellValues.row.payload?.user_performed_invite?.region_id ||
              'N/A'}
          </Box>
        );
      }
    },
    {
      field: 'role',
      headerName: 'Role',
      minWidth: 100,
      flex: 0.75,
      filterOperators: textFilterOperators,
      renderCell: (cellValues: GridRenderEditCellParams) => {
        return (
          <Box
            component={'span'}
            aria-label={`Role for Log ${cellValues.row.id}: ${cellValues.row.payload?.role || 'N/A'}`}
          >
            {cellValues.row.payload?.role || 'N/A'}
          </Box>
        );
      }
    },
    {
      field: 'state',
      headerName: 'State',
      minWidth: 100,
      flex: 1,
      filterOperators: textFilterOperators,
      renderCell: (cellValues: GridRenderEditCellParams) => {
        return (
          <Box
            component={'span'}
            aria-label={`State for Log ${cellValues.row.id}: ${
              cellValues.row.payload?.state ||
              cellValues.row.payload?.user_performed_assignment?.state ||
              cellValues.row.payload?.user_performed_removal?.state ||
              cellValues.row.payload?.user_performed_approval?.state ||
              cellValues.row.payload?.user_performed_invite?.state ||
              cellValues.row.payload?.user?.state ||
              'N/A'
            }`}
          >
            {cellValues.row.payload?.state ||
              cellValues.row.payload?.user_performed_assignment?.state ||
              cellValues.row.payload?.user_performed_removal?.state ||
              cellValues.row.payload?.user_performed_approval?.state ||
              cellValues.row.payload?.user_performed_invite?.state ||
              cellValues.row.payload?.user?.state ||
              'N/A'}
          </Box>
        );
      }
    },
    {
      field: 'user_type',
      headerName: 'User Type',
      minWidth: 100,
      flex: 1.5,
      filterOperators: textFilterOperators,
      renderCell: (cellValues: GridRenderEditCellParams) => {
        return (
          <Box
            component={'span'}
            aria-label={`User Type for Log ${cellValues.row.id}:
            ${
              cellValues.row.payload?.user?.user_type ||
              cellValues.row.payload?.user_to_approve?.user_type ||
              cellValues.row.payload?.removal_result?.user_deleted?.user_type ||
              cellValues.row.payload?.removal_result?.role_deleted?.user
                ?.user_type ||
              cellValues.row.payload?.approval_results?.role_deleted?.user
                ?.user_type ||
              'N/A'
            }`}
          >
            {cellValues.row.payload?.user?.user_type ||
              cellValues.row.payload?.user_to_approve?.user_type ||
              cellValues.row.payload?.removal_result?.user_deleted?.user_type ||
              cellValues.row.payload?.removal_result?.role_deleted?.user
                ?.user_type ||
              cellValues.row.payload?.approval_results?.role_deleted?.user
                ?.user_type ||
              'N/A'}
          </Box>
        );
      }
    },
    {
      field: 'created_at',
      headerName: 'Timestamp',
      minWidth: 100,
      flex: 1.25,
      renderCell: (cellValues: GridRenderEditCellParams) => {
        return (
          <Box
            component={'span'}
            aria-label={`Timestamp for Log ${cellValues.row.id}: ${cellValues.value}`}
          >
            {formatTimestamp(cellValues.row.created_at)}
          </Box>
        );
      }
    },
    {
      field: 'result',
      headerName: 'Result',
      minWidth: 100,
      flex: 1,
      renderCell: (cellValues: GridRenderEditCellParams) => {
        const isSuccess = cellValues.row.result === 'success';
        return (
          <Box
            component={'span'}
            aria-label={`Result for Log ${cellValues.row.id}: ${cellValues.row.result}`}
            sx={{ display: 'flex', alignItems: 'center', gap: '4px' }}
            data-testid={`result-${cellValues.row.id}`}
          >
            {isSuccess ? (
              <CheckCircleIcon sx={{ color: '#6c757d' }} />
            ) : (
              <CancelIcon sx={{ color: '#6c757d' }} />
            )}
            {cellValues.row.result}
          </Box>
        );
      }
    },
    {
      field: 'details',
      headerName: 'Payload',
      maxWidth: 70,
      flex: 0.5,
      filterable: false,
      sortable: false,
      renderCell: (cellValues: GridRenderEditCellParams) => (
        <IconButton
          aria-label={`Details for Log ${cellValues.row.id}`}
          tabIndex={cellValues.tabIndex}
          color="primary"
          onClick={() => {
            setOpenDialog(true);
            setDialogDetails(cellValues.row);
          }}
          data-testid={`payload-button-${cellValues.row.id}`}
        >
          <OpenInNewIcon />
        </IconButton>
      )
    }
  ];

  return (
    <Box display="flex">
      <Paper elevation={2} sx={{ width: '100%', minHeight: '200px' }}>
        {loadingError && <Alert severity="warning">Error Loading Logs!</Alert>}
        <CustomDataGrid
          rows={logs.result}
          rowCount={logs.count}
          columns={logCols}
          filterMode="server"
          loading={isLoading}
          filterModel={filterModel}
          onFilterModelChange={(model) => {
            const cleanedModel = cleanFilterModelItems(model, filterModel);
            setFilterModel(cleanedModel);
            setHasActiveFilters(!isFilterModelEmpty(cleanedModel));

            if (filterTimerRef.current) {
              clearTimeout(filterTimerRef.current);
              filterTimerRef.current = null;
            }

            filterTimerRef.current = window.setTimeout(() => {
              setPaginationModel((prev) => ({ ...prev, page: 0 }));
              setFilters(cleanedModel.items);
              filterTimerRef.current = null;
            }, SERVER_FILTER_DEBOUNCE_MS);
          }}
          slots={{
            toolbar: CustomToolbar
          }}
          slotProps={{
            basePopper: {
              placement: 'bottom-start'
            },
            toolbar: {
              disableExport: true,
              exportTitle: 'User Logs',
              hasActiveFilters
            } as any
          }}
          paginationMode="server"
          paginationModel={paginationModel}
          onPaginationModelChange={setPaginationModel}
          initialState={{
            sorting: {
              sortModel: [{ field: 'created_at', sort: 'desc' }]
            },
            columns: {
              columnVisibilityModel: {
                role: false,
                region: false,
                state: false,
                acting_user_email: false,
                acted_on_user_email: false
              }
            }
          }}
          pageSizeOptions={DATA_GRID_PAGE_SIZE_OPTIONS}
          disableRowSelectionOnClick
          showToolbar
        />
      </Paper>
      <Dialog
        open={openDialog}
        onClose={() => setOpenDialog(false)}
        scroll="paper"
        fullWidth
        maxWidth="lg"
      >
        <DialogTitle>Payload Details</DialogTitle>
        <DialogContent>
          <Box
            sx={{
              fontSize: '12px',
              padding: 2,
              backgroundColor: 'black',
              color: 'white',
              whiteSpace: 'pre-wrap',
              wordBreak: 'break-word'
            }}
          >
            <pre data-testid="payload-pre">
              {JSON.stringify(dialogDetails?.payload, null, 2)}
            </pre>
          </Box>
        </DialogContent>
      </Dialog>
    </Box>
  );
};
