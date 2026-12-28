import React from 'react';

// Material-UI Components
import Box from '@mui/material/Box';
import Grid from '@mui/material/Grid';
import Typography from '@mui/material/Typography';

// Assets
import cisa_logo from '@/assets/cisaSeal.svg';

export const CrossfeedWarning: React.FC = () => {
  return (
    <Box sx={{ width: '100%', maxWidth: '900px', mx: 'auto' }}>
      <Grid
        container
        spacing={1}
        sx={{
          border: '2px solid #047d95',
          padding: 1
        }}
      >
        <Grid
          size={{ xs: 12, sm: 4, md: 3, lg: 2 }}
          display="flex"
          justifyContent="center"
        >
          <Box m="auto">
            <img
              alt="Cybersecurity & Infrastructure Security Agency LOGO"
              src={cisa_logo}
              width="140px"
            />
          </Box>
        </Grid>
        <Grid size={{ xs: 12, sm: 8, md: 9, lg: 10 }}>
          <Typography variant="h6" textAlign="center">
            WARNING
          </Typography>
          <Typography
            variant="caption"
            component="div"
            fontSize={11}
            lineHeight={1}
          >
            CyHy Dashboard is hosted by Department of Homeland Security (DHS)
            Cybersecurity and Infrastructure Security Agency (CISA)
            Cybersecurity Division (CSD) Vulnerability Management (VM) Attack
            Surface Management (ASM). Use of this computer system is subject to
            monitoring for all unlawful purposes, including to ensure their use
            is authorized, for management of the system, for protection against
            security threats, ensure survivability, and maintain operational
            security. All information, including information placed on or sent
            to this system may be monitored. Monitoring includes activities by
            authorized US Government entities to test or verify the security of
            this system.
            <br />
            <br />
            Use of the computer system, authorized or unauthorized, constitutes
            consent to monitoring of this system. Unauthorized use may subject
            you to criminal prosecution. Evidence of unauthorized use collected
            during monitoring may be used for administrative, criminal, or other
            adverse action. Use of this system constitutes to monitoring for
            these purposes. Use of this system implies understanding of these
            items and conditions.
          </Typography>
        </Grid>
      </Grid>
    </Box>
  );
};
