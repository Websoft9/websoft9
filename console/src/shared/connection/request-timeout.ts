export const API_REQUEST_TIMEOUT_MS = 60_000
export const LIFECYCLE_REQUEST_TIMEOUT_MS = 10 * 60_000
export const LONG_RUNNING_REQUEST_TIMEOUT_MS = 10 * 60_000

const LIFECYCLE_REQUEST_PATH_PATTERN = /^\/api\/(?:compose-)?apps\/[^/]+\/(?:start|stop|restart)$/

const LONG_RUNNING_REQUEST_PATH_PATTERNS = [
    /^\/api\/(?:compose-)?apps\/[^/]+\/(?:redeploy|uninstall|remove|content)$/,
    /^\/api\/apps\/[^/]+\/error\/remove$/,
    /^\/api\/compose-apps\/[^/]+$/,
    /^\/api\/apps\/[^/]+\/access\/(?:domains(?:\/[^/]+)?|ports|root-url|profile|certificates\/(?:letsencrypt|custom))$/,
    /^\/api\/settings\/platform_gateway\/(?:apply|apply-letsencrypt-cert|generate-self-signed-cert|upload-cert)$/,
    /^\/api\/backup\/(?:[^/]+|snapshots\/[^/]+|restore\/[^/]+\/[^/]+)$/,
]

export function getApiRequestTimeoutMs(pathname: string | null) {
    if (!pathname) {
        return API_REQUEST_TIMEOUT_MS
    }
    if (LIFECYCLE_REQUEST_PATH_PATTERN.test(pathname)) {
        return LIFECYCLE_REQUEST_TIMEOUT_MS
    }
    if (LONG_RUNNING_REQUEST_PATH_PATTERNS.some((pattern) => pattern.test(pathname))) {
        return LONG_RUNNING_REQUEST_TIMEOUT_MS
    }
    return API_REQUEST_TIMEOUT_MS
}
