import { Field, Input } from '@dhis2/ui'
import { useEffect, useRef, useState } from 'react'
import { api, ApiError } from '../../api/client'
import styles from './PipelineForm.module.css'

type Option = { value: string; label: string; detail: string }

const DEBOUNCE_MS = 250

/**
 * A setting chosen from the destination: typing searches it through
 * POST /pipelines/lookups/{plugin}/{lookup}, and the stored id is the value. Typed text is the
 * value until an option is chosen, so a pasted id still works.
 */
export function LookupInput({
    id,
    label,
    help,
    required,
    plugin,
    lookup,
    value,
    knownLabel,
    onChange,
    context,
    error,
}: {
    id: string
    label: string
    help?: string
    required?: boolean
    plugin: string
    lookup: string
    value: string
    knownLabel?: string
    onChange: (value: string) => void
    /** The settings entered so far and the asking row, read when a search starts. */
    context: () => { settings: Record<string, unknown>; row?: Record<string, unknown> | null }
    error?: string
}) {
    const [text, setText] = useState(knownLabel || value)
    const [chosen, setChosen] = useState(knownLabel ?? '')
    const [state, setState] = useState<{ open: boolean; options: Option[]; status: string | null; error?: boolean }>({
        open: false,
        options: [],
        status: null,
    })
    const [active, setActive] = useState(-1)
    const timer = useRef<ReturnType<typeof setTimeout>>(undefined)
    const controller = useRef<AbortController>(undefined)
    // The search runs after a pause in typing, so it reads the form as it is then, not as it was.
    const latestContext = useRef(context)
    useEffect(() => {
        latestContext.current = context
    })

    useEffect(
        () => () => {
            clearTimeout(timer.current)
            controller.current?.abort()
        },
        [],
    )

    const search = async (query: string) => {
        controller.current?.abort()
        const abort = new AbortController()
        controller.current = abort
        setState({ open: true, options: [], status: 'Searching…' })
        try {
            const { data, error, response } = await api.POST('/pipelines/lookups/{plugin_id}/{lookup}', {
                params: { path: { plugin_id: plugin, lookup } },
                body: { q: query, ...latestContext.current() },
                signal: abort.signal,
            })
            if (!response.ok || !data) throw new ApiError(response.status, error)
            setActive(-1)
            setState({ open: true, options: data.options, status: data.options.length ? null : 'No match' })
        } catch (error) {
            if ((error as Error).name === 'AbortError') return
            setState({ open: true, options: [], status: (error as Error).message || 'The lookup failed', error: true })
        }
    }
    const schedule = (typed: string) => {
        clearTimeout(timer.current)
        timer.current = setTimeout(() => void search(typed === chosen ? '' : typed.trim()), DEBOUNCE_MS)
    }
    const close = () => {
        clearTimeout(timer.current)
        controller.current?.abort()
        setState({ open: false, options: [], status: null })
    }
    const choose = (option: Option) => {
        onChange(option.value)
        setChosen(option.label)
        setText(option.label)
        close()
    }

    return (
        <Field
            label={label}
            helpText={help}
            required={required}
            name={id}
            error={Boolean(error)}
            validationText={error}
        >
            <div className={styles.lookup}>
                <Input
                    name={id}
                    value={text}
                    placeholder="Search by name or paste an id"
                    autoComplete="off"
                    role="combobox"
                    onChange={({ value: typed = '' }) => {
                        setText(typed)
                        if (typed.trim() !== chosen) {
                            setChosen('')
                            onChange(typed.trim())
                        }
                        schedule(typed)
                    }}
                    onFocus={() => {
                        if (!state.open) schedule(text)
                    }}
                    onBlur={close}
                    onKeyDown={(_, event) => {
                        if (event.key === 'ArrowDown') {
                            event.preventDefault()
                            if (!state.open) schedule(text)
                            else setActive((active + 1) % Math.max(state.options.length, 1))
                        } else if (event.key === 'ArrowUp') {
                            event.preventDefault()
                            setActive((active - 1 + state.options.length) % Math.max(state.options.length, 1))
                        } else if (event.key === 'Enter' && state.open && active >= 0 && state.options[active]) {
                            event.preventDefault()
                            choose(state.options[active])
                        } else if (event.key === 'Escape' && state.open) {
                            event.preventDefault()
                            close()
                        }
                    }}
                />
                {state.open && (
                    <ul className={styles.lookupResults} role="listbox">
                        {state.status && (
                            <li className={state.error ? styles.lookupError : styles.lookupStatus}>{state.status}</li>
                        )}
                        {state.options.map((option, index) => (
                            <li
                                key={option.value}
                                role="option"
                                aria-selected={index === active}
                                className={index === active ? styles.lookupActive : undefined}
                                // mousedown, not click: the input's blur would close the list first.
                                onMouseDown={(event) => {
                                    event.preventDefault()
                                    choose(option)
                                }}
                            >
                                <span>{option.label}</span>
                                <small>{option.detail ? `${option.value} · ${option.detail}` : option.value}</small>
                            </li>
                        ))}
                    </ul>
                )}
            </div>
        </Field>
    )
}
