export const API_REQUEST_TIMEOUT_MS = 30_000
export const LIFECYCLE_REQUEST_TIMEOUT_MS = 5 * 60_000

const LIFECYCLE_REQUEST_PATH_PATTERN = /^\/api\/(?:compose-)?apps\/[^/]+\/(?:start|stop|restart)$/

export function getApiRequestTimeoutMs(pathname: string | null) {
    return pathname && LIFECYCLE_REQUEST_PATH_PATTERN.test(pathname)
        ? LIFECYCLE_REQUEST_TIMEOUT_MS
        : API_REQUEST_TIMEOUT_MS
}
