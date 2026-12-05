// The choice of no value in a select, which shows nothing for an empty string.
export const UNSET = '__unset__'

export function optionalNote(required: boolean) {
    return required ? '' : ' (optional)'
}
