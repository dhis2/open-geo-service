import { instanceUrl } from '../../app/config'
import styles from './Workflows.module.css'

/**
 * Opens the openEO editor, where workflows are run and written: an application of its own, whose logo leads back
 * here. Given a `workflow`, the editor starts with that one and its parameter form open.
 */
export function EditorLink({ workflow }: { workflow?: string }) {
    const start = workflow ? `?process=${encodeURIComponent(workflow)}&edit-node=1` : ''
    return (
        <a className={styles.editor} href={instanceUrl(`/openeo/${start}`)}>
            Go to openEO Editor
        </a>
    )
}

/** The editor showing a workflow's steps as a diagram, which it reads from the workflow's full address. */
export function stepsUrl(workflow: string): string {
    const graph = new URL(instanceUrl(`/process_graphs/${encodeURIComponent(workflow)}`), window.location.href)
    return instanceUrl(`/openeo/?process=${encodeURIComponent(graph.href)}`)
}
