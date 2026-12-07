import { NoticeBox } from '@dhis2/ui'
import type { ReactNode } from 'react'
import { useAccount } from '../api/queries'
import { instanceUrl } from '../app/config'

/**
 * Shows `children` (a page's forms) when the viewer may use the operator actions, and otherwise
 * says why not: this server is a reader of data another process writes, or a prompt to sign in
 * as an operator.
 *
 * `action` completes "to ...", for example "ingest data here". The server refuses the actions
 * regardless; this only saves a visitor from forms they cannot use.
 */
export function Actions({ action, children }: { action: string; children: ReactNode }) {
    const { data } = useAccount()
    if (!data) {
        return null
    }
    if (data.actions_closed === 'reader') {
        return <NoticeBox title="Reader">{READER_NOTE}</NoticeBox>
    }
    if (data.actions_closed === 'sign-in') {
        return <SignInNote action={action} signedInAs={data.signed_in ? data.name : null} />
    }
    return <>{children}</>
}

export const READER_NOTE =
    'This server serves data that another GeoService process writes. Data is ingested, synced and scheduled there.'

/** Whether the viewer may use the operator actions, for a page that only hides a button. */
export function useMayOperate(): boolean {
    const { data } = useAccount()
    return data?.actions_closed === null
}

function SignInNote({ action, signedInAs }: { action: string; signedInAs: string | null }) {
    const next = encodeURIComponent(window.location.pathname + window.location.search)
    const link = <a href={instanceUrl(`/sign-in?next=${next}`)}>Sign in</a>
    if (signedInAs === null) {
        return (
            <p>
                {link} as an operator to {action}.
            </p>
        )
    }
    return (
        <p>
            You are signed in as {signedInAs}, who is not an operator. {link} as one to {action}.
        </p>
    )
}
