/** Offer *content* to the reader as a file named *filename*. */
export function save(content: string, type: string, filename: string) {
    const url = URL.createObjectURL(new Blob([content], { type }))
    const link = document.createElement('a')
    link.href = url
    link.download = filename
    link.click()
    URL.revokeObjectURL(url)
}
