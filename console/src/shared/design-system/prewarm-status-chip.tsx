import { Chip, CircularProgress, SvgIcon } from '@mui/material'

/**
 * Image prewarm states share one visual language across the App Store and Scheduled Tasks. Both
 * surfaces previously styled their own chips, so the same state could render with different colors
 * and text contrast depending on where it appeared.
 *
 * `idle` is not a queue state: it labels the call to action shown while nothing has been pulled yet,
 * so the version field can offer "prewarm" with the very same badge instead of a second control.
 */
export type PrewarmStatusState = 'idle' | 'queued' | 'running' | 'success' | 'failed' | 'cancelled'

const STATE_SOLID_BACKGROUND: Record<PrewarmStatusState, string> = {
    idle: '#2563eb',
    queued: '#0277bd',
    running: '#0277bd',
    success: '#2e7d32',
    failed: '#d32f2f',
    cancelled: '#64748b',
}

/** Tinted variant: the same hue as the state, used inside dense fields where a solid block shouts. */
const STATE_TONAL_FOREGROUND: Record<PrewarmStatusState, string> = {
    idle: '#2563eb',
    queued: '#0277bd',
    running: '#0277bd',
    success: '#2e7d32',
    failed: '#d32f2f',
    cancelled: '#64748b',
}

const STATE_TONAL_BACKGROUND: Record<PrewarmStatusState, string> = {
    idle: 'rgba(37, 99, 235, 0.10)',
    queued: 'rgba(2, 119, 189, 0.10)',
    running: 'rgba(2, 119, 189, 0.10)',
    success: 'rgba(46, 125, 50, 0.10)',
    failed: 'rgba(211, 47, 47, 0.10)',
    cancelled: 'rgba(100, 116, 139, 0.10)',
}

type PrewarmStatusChipProps = {
    state: PrewarmStatusState
    label: string
    /** Chip height in pixels. The App Store field uses 22, the Scheduled Tasks table uses 20. */
    height?: number
    fontSize?: number
    /** `solid` stays the default so every existing surface keeps its contrast. */
    variant?: 'solid' | 'tonal'
    /** Turns the badge into the entry point for the pull, so no separate button is needed. */
    onClick?: () => void
    title?: string
}

/** Every state carries a glyph, so the badge never relies on colour alone. */
const STATE_ICON_PATH: Record<PrewarmStatusState, string | null> = {
    idle: 'M19.35 10.04A7.49 7.49 0 0 0 12 4C9.11 4 6.6 5.64 5.35 8.04A5.994 5.994 0 0 0 0 14c0 3.31 2.69 6 6 6h13c2.76 0 5-2.24 5-5 0-2.64-2.05-4.78-4.65-4.96zM17 13l-5 5-5-5h3V9h4v4h3z',
    queued: 'M11.99 2C6.47 2 2 6.48 2 12s4.47 10 9.99 10C17.52 22 22 17.52 22 12S17.52 2 11.99 2zM12 20c-4.42 0-8-3.58-8-8s3.58-8 8-8 8 3.58 8 8-3.58 8-8 8zm.5-13H11v6l5.25 3.15.75-1.23-4.5-2.67z',
    running: null,
    success: 'M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm-2 15-5-5 1.41-1.41L10 14.17l7.59-7.59L19 8l-9 9z',
    failed: 'M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm1 15h-2v-2h2v2zm0-4h-2V7h2v6z',
    cancelled: 'M19.35 10.04A7.49 7.49 0 0 0 12 4C9.11 4 6.6 5.64 5.35 8.04A5.994 5.994 0 0 0 0 14c0 3.31 2.69 6 6 6h13c2.76 0 5-2.24 5-5 0-2.64-2.05-4.78-4.65-4.96zM17 13l-5 5-5-5h3V9h4v4h3z',
}

export function PrewarmStatusChip({ state, label, height = 20, fontSize = 11, variant = 'solid', onClick, title }: PrewarmStatusChipProps) {
    const running = state === 'running'
    const tonal = variant === 'tonal'
    const foreground = tonal ? STATE_TONAL_FOREGROUND[state] : '#ffffff'
    const background = tonal ? STATE_TONAL_BACKGROUND[state] : STATE_SOLID_BACKGROUND[state] ?? STATE_SOLID_BACKGROUND.queued
    return (
        <Chip
            className="prewarm-status-chip"
            icon={running
                ? <CircularProgress size={height <= 20 ? 10 : 11} sx={{ color: foreground }} />
                : STATE_ICON_PATH[state]
                    ? <SvgIcon sx={{ fontSize: height <= 20 ? 12 : 13 }} viewBox="0 0 24 24"><path d={STATE_ICON_PATH[state] as string} /></SvgIcon>
                    : undefined}
            label={label}
            onClick={onClick}
            // The badge lives inside a select field, whose root opens the menu on mousedown; stopping
            // that one event keeps a single click on the badge a click on the badge.
            onMouseDown={(event) => {
                if (onClick) event.stopPropagation()
            }}
            size="small"
            title={title}
            sx={{
                height,
                borderRadius: tonal ? '4px' : '2px',
                fontWeight: tonal ? 500 : 600,
                flexShrink: 0,
                color: foreground,
                // `-webkit-text-fill-color` is inherited and wins over `color`, so a container that
                // sets it (the version field does) would otherwise render this label dark.
                WebkitTextFillColor: foreground,
                backgroundColor: background,
                cursor: onClick ? 'pointer' : 'default',
                transition: 'filter 120ms ease',
                '&:hover': onClick ? { filter: 'brightness(0.94)' } : undefined,
                '& .MuiChip-icon': {
                    ml: 0.75,
                    mr: -0.25,
                    color: foreground,
                },
                '& .MuiChip-label': { px: 0.75, fontSize },
            }}
        />
    )
}
