import { Box, IconButton, Tooltip } from '@mui/material'
import type { ReactNode } from 'react'
import type { SxProps, Theme } from '@mui/material/styles'

import { getSurfacePalette } from './surface-theme'

type PageHeaderActionGroupProps = {
    children: ReactNode
}

/**
 * Holds the page-level action buttons (refresh, favorites, sync, …).
 *
 * Every page renders its actions through this component so the buttons land in
 * the same spot and keep the same size instead of drifting page by page.
 */
export function PageHeaderActionGroup({ children }: PageHeaderActionGroupProps) {
    return (
        <Box
            sx={{
                display: { xs: 'flex', md: 'grid' },
                gridAutoFlow: { md: 'column' },
                gridAutoColumns: { md: '26px' },
                gridTemplateRows: { md: '20px' },
                columnGap: { md: 0 },
                gap: { xs: 0.75, md: 0 },
                justifyContent: 'flex-end',
                justifyItems: { md: 'center' },
                alignItems: 'center',
                flexShrink: 0,
                alignSelf: 'start',
                pt: 0,
                mt: 0.05,
            }}
        >
            {children}
        </Box>
    )
}

type PageHeaderActionButtonProps = {
    label: string
    onClick: () => void
    children: ReactNode
    darkMode?: boolean
    disabled?: boolean
    ariaLabel?: string
    sx?: SxProps<Theme>
}

/** A single icon button inside {@link PageHeaderActionGroup}. */
export function PageHeaderActionButton({
    label,
    onClick,
    children,
    darkMode = false,
    disabled = false,
    ariaLabel,
    sx,
}: PageHeaderActionButtonProps) {
    const palette = getSurfacePalette(darkMode)

    return (
        <Tooltip title={label}>
            <IconButton
                aria-label={ariaLabel ?? label}
                className="app-shell-page-action"
                color="inherit"
                disabled={disabled}
                onClick={onClick}
                size="small"
                title={label}
                sx={[
                    {
                        width: { xs: 34, md: 26 },
                        minWidth: { xs: 34, md: 26 },
                        maxWidth: { xs: 34, md: 26 },
                        height: { xs: 34, md: 26 },
                        minHeight: { xs: 34, md: 26 },
                        maxHeight: { xs: 34, md: 26 },
                        padding: 0.25,
                        borderRadius: { xs: '10px', md: '2px' },
                        color: palette.subtleText,
                        '&:hover': {
                            background: palette.panelSoft,
                            color: palette.text,
                            boxShadow: '0 1px 2px rgba(15, 23, 42, 0.06)',
                        },
                        '& .MuiSvgIcon-root': {
                            fontSize: 20,
                        },
                    },
                    ...(Array.isArray(sx) ? sx : [sx]),
                ]}
            >
                {children}
            </IconButton>
        </Tooltip>
    )
}
