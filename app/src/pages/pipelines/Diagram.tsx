import { useEffect, useRef } from 'react'
import { useDiagram } from './api'
import styles from './Diagram.module.css'

/**
 * A pipeline's automation diagram, drawn by the server (GET /automation/pipelines/{id}/diagram)
 * and placed inline, so its boxes keep their links to the pages they stand for. Hovering or
 * focusing a box lights up everything it comes from and everything it feeds.
 */
export function PipelineDiagram({ pipelineId }: { pipelineId: string }) {
    const { data } = useDiagram(pipelineId)
    const ref = useRef<HTMLDivElement>(null)
    useEffect(() => {
        const svg = ref.current?.querySelector<SVGSVGElement>('.automation-graph')
        return svg ? highlightChains(svg) : undefined
    }, [data])
    if (!data) {
        return null
    }
    return (
        <div
            ref={ref}
            className={styles.canvas}
            // The server's own drawing of stored names, escaped there.
            dangerouslySetInnerHTML={{ __html: data }}
        />
    )
}

const LINES: [string, string][] = [
    ['origin', 'comes from'],
    ['updates', 'updates'],
    ['input', 'read as an input'],
    ['delivers', 'delivers'],
]

// The symbols for what starts a step, as the diagram draws them (automation/graph.py).
const ICONS: [string, string][] = [
    ['sync schedule', '<circle cx="5" cy="5" r="4.2"/><path d="M5 2.6 V5 L6.8 6.2"/>'],
    ['runs on update', '<path class="ag-icon-solid" d="M6.2 0.4 L1.6 5.6 H4.6 L3.6 9.6 L8.4 4.2 H5.4 Z"/>'],
    [
        'runs by hand',
        '<path d="M3.4 9.4 V3.2 a1 1 0 0 1 2 0 V6 M5.4 5.4 a1 1 0 0 1 2 0 V6.6 M7.4 6 a1 1 0 0 1 2 0 V7.6 C9.4 9 8.4 9.8 7 9.8 H5.2 L2 7.2 a0.9 0.9 0 0 1 1.4 -1"/>',
    ],
]

/** The diagram's key: the kinds of arrow, and the symbols for what starts a step. */
export function DiagramLegend() {
    return (
        <div className={styles.legend} aria-label="Legend">
            {LINES.map(([kind, text]) => (
                <span key={kind}>
                    <i className={`${styles.key} ${styles[`key-${kind}`] ?? ''}`} />
                    {text}
                </span>
            ))}
            {ICONS.map(([text, icon]) => (
                <span key={text}>
                    <svg className={styles.keyIcon} width="14" height="14" viewBox="-0.5 -0.5 11 11" aria-hidden="true">
                        <g className="ag-icon" dangerouslySetInnerHTML={{ __html: icon }} />
                    </svg>
                    {text}
                </span>
            ))}
        </div>
    )
}

/**
 * Lights up a box's chain while it is hovered or focused.
 * Returns the cleanup that removes the listeners.
 */
function highlightChains(svg: SVGSVGElement): () => void {
    const litMarker = svg.querySelector('marker[id^="ag-arrow-lit"]')
    const lit = litMarker ? `url(#${litMarker.id})` : null
    const edges = [...svg.querySelectorAll<SVGPathElement>('.ag-edge')]
    const up = new Map<string, string[]>()
    const down = new Map<string, string[]>()
    const markers = new Map<SVGPathElement, string | null>()
    for (const edge of edges) {
        const { source = '', target = '' } = edge.dataset
        down.set(source, [...(down.get(source) ?? []), target])
        up.set(target, [...(up.get(target) ?? []), source])
        markers.set(edge, edge.getAttribute('marker-end'))
    }
    const reach = (start: string, links: Map<string, string[]>) => {
        const seen = new Set([start])
        const queue = [start]
        while (queue.length) {
            for (const next of links.get(queue.shift()!) ?? []) {
                if (!seen.has(next)) {
                    seen.add(next)
                    queue.push(next)
                }
            }
        }
        return seen
    }
    const clear = () => {
        svg.classList.remove('ag-focus')
        svg.querySelectorAll('.ag-lit').forEach((element) => element.classList.remove('ag-lit'))
        for (const [edge, marker] of markers) {
            if (marker) edge.setAttribute('marker-end', marker)
        }
    }
    const light = (id: string) => {
        clear()
        const before = reach(id, up)
        const after = reach(id, down)
        const onChain = (element: SVGElement) => {
            const { source = '', target = '' } = element.dataset
            return (before.has(source) && before.has(target)) || (after.has(source) && after.has(target))
        }
        svg.classList.add('ag-focus')
        svg.querySelectorAll<SVGElement>('.ag-node').forEach((node) => {
            const nodeId = node.dataset.id ?? ''
            if (before.has(nodeId) || after.has(nodeId)) node.classList.add('ag-lit')
        })
        svg.querySelectorAll<SVGElement>('.ag-edge-text').forEach((label) => {
            if (onChain(label)) label.classList.add('ag-lit')
        })
        for (const edge of edges) {
            if (onChain(edge)) {
                edge.classList.add('ag-lit')
                if (lit && !edge.classList.contains('ag-edge-delivers')) edge.setAttribute('marker-end', lit)
            }
        }
    }
    const removers: (() => void)[] = []
    svg.querySelectorAll<SVGElement>('.ag-node').forEach((node) => {
        const target = node.closest('a') ?? node
        const enter = () => light(node.dataset.id ?? '')
        for (const [event, handler] of [
            ['pointerenter', enter],
            ['pointerleave', clear],
            ['focusin', enter],
            ['focusout', clear],
        ] as const) {
            target.addEventListener(event, handler)
            removers.push(() => target.removeEventListener(event, handler))
        }
    })
    return () => removers.forEach((remove) => remove())
}
