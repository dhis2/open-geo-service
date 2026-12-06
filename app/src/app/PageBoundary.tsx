import { NoticeBox } from '@dhis2/ui'
import { Component, type ReactNode } from 'react'

/**
 * Keeps the frame when a page fails to load or draw, and says so, instead of leaving the
 * window blank. Layout gives it the address as its key, so moving to another page starts afresh.
 */
export class PageBoundary extends Component<{ children: ReactNode }, { error: Error | null }> {
    state = { error: null as Error | null }

    static getDerivedStateFromError(error: Error) {
        return { error }
    }

    render() {
        if (this.state.error) {
            return (
                <NoticeBox error title="This page could not be shown">
                    {this.state.error.message} Reload the page to try again.
                </NoticeBox>
            )
        }
        return this.props.children
    }
}
