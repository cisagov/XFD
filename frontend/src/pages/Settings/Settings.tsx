import React from 'react';

// Material UI
import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import Typography from '@mui/material/Typography';

// Context
import { useAuthContext } from '@/context';

const Settings: React.FC = () => {
  const { logout, user } = useAuthContext();

  return (
    <Box
      sx={{
        width: '100%',
        maxWidth: '1152px',
        mx: 'auto',
        mt: 4
      }}
    >
      <Typography variant="h4" component="h1">
        My Account
      </Typography>
      <Box my={4}>
        <Typography variant="h6" component="h2">
          Name: {user?.full_name}
        </Typography>
        <Typography variant="h6" component="h2">
          Email: {user?.email}
        </Typography>
        <Typography variant="h6" component="h2">
          Member of:{' '}
          {(user &&
            (user.roles || [])
              .filter((role) => role.approved)
              .map((role) => role.organization.name)
              .join(', ')) ||
            'None'}
        </Typography>
        <Typography variant="h6" component="h2">
          Region: {user?.region_id || 'None'}
        </Typography>
      </Box>
      <Button variant="contained" color="primary" onClick={logout}>
        Logout
      </Button>
    </Box>
  );
};

export default Settings;
