import React, { useEffect } from 'react';

// Material-UI Components
import Alert from '@mui/material/Alert';
import AlertTitle from '@mui/material/AlertTitle';
import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import Grid from '@mui/material/Grid';
import Typography from '@mui/material/Typography';

// Components
import { CrossfeedWarning } from '@/components/WarningBanner';

// Constants
import { ENDPOINTS } from '@/constants/endpoints';

// Context
import { useAuthContext } from '@/context';

// Types
import { MaintenanceNotification } from '@/types';

// Utils
import { logger } from '@/utils/logger';

const MaintenanceAlert: React.FC<any> = ({ notification }) => {
  if (!notification) return null;
  const isLoginUnavailable =
    notification?.maintenance_type === 'major' &&
    notification?.status === 'active';
  const titleText = isLoginUnavailable
    ? 'CyHy Dashboard Major Maintenance: Login Not Available'
    : 'CyHy Dashboard Maintenance Notification';
  return (
    <Grid size={{ xs: 12 }}>
      <Alert severity="warning">
        <AlertTitle>{titleText}</AlertTitle>
        {notification?.message}
      </Alert>
    </Grid>
  );
};

const LoginButton = () => {
  const redirectToAuth = () => {
    const next = encodeURIComponent(window.location.pathname || '/');
    window.location.href = `${import.meta.env.VITE_API_URL}/saml/login?next=${next}`;
  };

  return (
    <Button
      onClick={redirectToAuth}
      variant="contained"
      size="large"
      style={{ width: 'fit-content' }}
    >
      Sign in with LOGIN.GOV
    </Button>
  );
};

export const AuthLogin: React.FC<{ showSignUp?: boolean }> = () => {
  const { apiGet } = useAuthContext();
  const [notification, setNotification] =
    React.useState<MaintenanceNotification | null>(null);
  const fetchNotifications = React.useCallback(async () => {
    try {
      const rows = await apiGet<MaintenanceNotification[]>(
        ENDPOINTS.NOTIFICATIONS
      );
      // Updated maintenance window banner check
      const now = new Date();
      const activeRow = rows.find((row: MaintenanceNotification) => {
        const start = new Date(row.start_datetime);
        const end = new Date(row.end_datetime);
        return row.status === 'active' && start <= now && now <= end;
      });

      const activeNotification = activeRow ?? null;
      setNotification(activeNotification);
    } catch (e: any) {
      logger.error('AuthLogin.fetchNotifications failed:', { error: e });
    }
  }, [apiGet]);
  useEffect(() => {
    fetchNotifications();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <Box display="flex" flexDirection="column" height={'calc(100vh - 108px)'}>
      {notification && <MaintenanceAlert notification={notification} />}
      <Box flex={0.5} display="flex" />
      <Box
        flex={0.5}
        display="flex"
        justifyContent="center"
        alignItems="center"
      >
        <Typography variant="h1" textAlign="center" mt={1}>
          Welcome to CyHy Dashboard
        </Typography>
      </Box>
      <Box
        flex={1}
        display="flex"
        justifyContent="center"
        alignItems="center"
        my={1}
      >
        <LoginButton />
      </Box>
      <Box flex={1} display="flex" />
      <Box justifyContent="center" alignItems="center" pb={5} mt={1}>
        <CrossfeedWarning />
      </Box>
    </Box>
  );
};
