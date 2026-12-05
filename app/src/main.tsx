import { CssReset, CssVariables } from '@dhis2/ui'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { App } from './app/App'

const queryClient = new QueryClient({
    defaultOptions: {
        // A refused request (404, 403) will not succeed by asking again.
        queries: { retry: (count, error) => count < 2 && !('status' in error && Number(error.status) < 500) },
    },
})

createRoot(document.getElementById('root')!).render(
    <StrictMode>
        <CssReset />
        <CssVariables colors spacers theme elevations />
        <QueryClientProvider client={queryClient}>
            <App />
        </QueryClientProvider>
    </StrictMode>,
)
