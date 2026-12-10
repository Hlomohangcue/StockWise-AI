export function parseFieldValidation(detail, fieldAliases) {
  const fieldErrors = {}
  const generalMessages = []
  const chunks = String(detail || '').split(/\s+(?=[a-zA-Z_][\w.]*:\s)/)

  for (const chunk of chunks) {
    const match = chunk.match(/^([a-zA-Z_][\w.]*)\s*:\s*(.+)$/)
    const field = match && fieldAliases[match[1].split('.').at(-1)]
    if (field) {
      fieldErrors[field] = fieldErrors[field]
        ? `${fieldErrors[field]} ${match[2]}`
        : match[2]
    } else if (chunk.trim()) {
      generalMessages.push(chunk.trim())
    }
  }

  return { fieldErrors, generalMessage: generalMessages.join(' ') }
}
