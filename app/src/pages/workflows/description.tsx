import { Fragment, type ReactNode } from 'react'
import styles from './Workflows.module.css'

// Workflow and process descriptions: Markdown, or for processes made from Python functions
// (earthkit's are numpydoc) reStructuredText. Only the constructs that occur are handled, and
// rendered as React elements, never as HTML: a description is text from a plugin.

export type Block = { code: string } | { bullets: string[] } | { text: string }

const MARKDOWN_LINK = /\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g
const BOLD = /\*\*(.+?)\*\*/g
const LIST_ITEM = /^\s*(?:[*-]|\d+\.)\s+/
const RST_ROLE = /:[a-z]+:`([^`]+)`/g
// Not a run of three: a Markdown fence is backticks too.
const RST_LITERAL = /(?<!`)``([^`]+)``(?!`)/g
const RST_DIRECTIVE = /^\s*\.\. [a-z]+::\s*$/
// Shown as tables on the page, so repeating them as prose would only duplicate them.
const SECTIONS_SHOWN_ELSEWHERE = new Set(['parameters', 'returns'])

/** "a  b\nc" as "a b c". */
export function collapse(text: string | null | undefined): string {
    return (text ?? '').trim().replace(/\s+/g, ' ')
}

/** The blocks of a description: paragraphs, bullet lists and code. */
export function descriptionBlocks(text: string | null | undefined): Block[] {
    const blocks: Block[] = []
    for (const [run, isCode] of splitFences(fromRst(text ?? ''))) {
        if (isCode) {
            blocks.push({ code: run.replace(/^\n+|\n+$/g, '') + '\n' })
            continue
        }
        for (const block of run.split('\n\n')) {
            const stripped = block.trim()
            if (!stripped) {
                continue
            }
            const lines = stripped.split('\n')
            if ('{['.includes(stripped.charAt(0)) && !/^\[[^\]]+\]\(https?:\/\//.test(stripped)) {
                blocks.push({ code: stripped })
            } else if (lines.every((line) => LIST_ITEM.test(line))) {
                blocks.push({ bullets: lines.map((line) => line.replace(LIST_ITEM, '').trim()) })
            } else {
                blocks.push({ text: collapse(stripped) })
            }
        }
    }
    return blocks
}

/** Renders the blocks of a description. */
export function Description({ blocks }: { blocks: Block[] }) {
    return (
        <div className={styles.prose}>
            {blocks.map((block, index) =>
                'code' in block ? (
                    <pre key={index} className={styles.pre}>
                        <code>{block.code}</code>
                    </pre>
                ) : 'bullets' in block ? (
                    <ul key={index} className={styles.bullets}>
                        {block.bullets.map((item, i) => (
                            <li key={i}>
                                <Inline text={item} />
                            </li>
                        ))}
                    </ul>
                ) : (
                    <p key={index}>
                        <Inline text={block.text} />
                    </p>
                ),
            )}
        </div>
    )
}

/** Inline Markdown: `code`, ``code``, **bold** and [text](http…) links; anything else stays text. */
export function Inline({ text }: { text: string }) {
    const parts = text.replaceAll('``', '`').split('`')
    return (
        <>
            {parts.map((part, index) =>
                index % 2 ? <code key={index}>{part}</code> : <Fragment key={index}>{links(part)}</Fragment>,
            )}
        </>
    )
}

function links(text: string): ReactNode[] {
    const nodes: ReactNode[] = []
    let last = 0
    for (const match of text.matchAll(MARKDOWN_LINK)) {
        nodes.push(...bold(text.slice(last, match.index), nodes.length))
        nodes.push(
            <a key={nodes.length} href={match[2]}>
                {match[1]}
            </a>,
        )
        last = match.index + match[0].length
    }
    nodes.push(...bold(text.slice(last), nodes.length))
    return nodes
}

function bold(text: string, key: number): ReactNode[] {
    return text
        .split(BOLD)
        .map((piece, index) => (index % 2 ? <strong key={`${key}-${index}`}>{piece}</strong> : piece))
        .filter((piece) => piece !== '')
}

/** The reStructuredText in a docstring as the Markdown the blocks are read from. */
function fromRst(text: string): string {
    return fencedRuns(text.replaceAll('\r\n', '\n'))
        .map(([run, isCode]) => (isCode ? run : rstProse(run)))
        .join('\n')
        .trim()
}

/** Runs of text, flagged when inside a fence; keeps the fence lines, so joining restores the input. */
function fencedRuns(text: string): [string, boolean][] {
    const runs: [string, boolean][] = []
    let buffer: string[] = []
    let fenced = false
    for (const line of text.split('\n')) {
        if (line.trimStart().startsWith('```')) {
            if (fenced) {
                buffer.push(line)
                runs.push([buffer.join('\n'), true])
                buffer = []
            } else {
                runs.push([buffer.join('\n'), false])
                buffer = [line]
            }
            fenced = !fenced
            continue
        }
        buffer.push(line)
    }
    runs.push([buffer.join('\n'), fenced])
    return runs
}

/** Runs of text without the fence lines, flagged when fenced; a fence may hold a blank line. */
function splitFences(text: string): [string, boolean][] {
    const runs: [string, boolean][] = []
    let buffer: string[] = []
    let fenced = false
    for (const line of text.split('\n')) {
        if (line.trimStart().startsWith('```')) {
            runs.push([buffer.join('\n'), fenced])
            buffer = []
            fenced = !fenced
            continue
        }
        buffer.push(line)
    }
    runs.push([buffer.join('\n'), fenced])
    return runs.filter(([run]) => run.trim())
}

function isSectionHeading(lines: string[], index: number): boolean {
    const title = lines[index]
    const rule = lines[index + 1]
    return !!title?.trim() && rule !== undefined && /^(?:-{3,}|={3,})$/.test(rule.trim())
}

function rstProse(text: string): string {
    // Inline first, or the literal pattern would match inside a fence a directive adds.
    const lines = text.replace(RST_LITERAL, '`$1`').replace(RST_ROLE, '`$1`').split('\n')
    const line = (at: number) => lines[at] ?? ''
    const out: string[] = []
    let index = 0
    while (index < lines.length) {
        if (isSectionHeading(lines, index)) {
            const title = line(index).trim()
            index += 2
            const body: string[] = []
            // To the next section, or to a blank-line break before closing prose.
            while (index < lines.length && !isSectionHeading(lines, index)) {
                if (!line(index).trim() && index + 1 < lines.length && !line(index + 1).trim()) {
                    break
                }
                body.push(line(index))
                index += 1
            }
            if (!SECTIONS_SHOWN_ELSEWHERE.has(title.toLowerCase())) {
                out.push('', `**${title}**`, '', ...body)
            }
            continue
        }
        if (RST_DIRECTIVE.test(line(index))) {
            index += 1
            while (index < lines.length && !line(index).trim()) {
                index += 1
            }
            const body: string[] = []
            while (index < lines.length && (/^[ \t]/.test(line(index)) || !line(index).trim())) {
                body.push(line(index))
                index += 1
            }
            // A formula is not prose: kept whole as code.
            const block = dedent(body).trim()
            if (block) {
                out.push('', '```', block, '```', '')
            }
            continue
        }
        out.push(line(index))
        index += 1
    }
    return out.join('\n')
}

function dedent(lines: string[]): string {
    const indents = lines.filter((line) => line.trim()).map((line) => line.length - line.trimStart().length)
    const common = indents.length ? Math.min(...indents) : 0
    return lines.map((line) => line.slice(Math.min(common, line.length - line.trimStart().length))).join('\n')
}
