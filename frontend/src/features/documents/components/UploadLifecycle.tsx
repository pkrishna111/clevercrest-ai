interface LifecycleStep {
  index: string
  label: string
  text: string
}

const lifecycleSteps: readonly LifecycleStep[] = [
  {
    index: '01',
    label: 'Upload',
    text: 'The document is received and stored against the collection you choose.',
  },
  {
    index: '02',
    label: 'Processing',
    text: 'CleverCrest prepares the document so its content can be understood.',
  },
  {
    index: '03',
    label: 'Approval',
    text: 'A reviewer confirms the document is accurate and fit to become knowledge.',
  },
  {
    index: '04',
    label: 'Available to knowledge',
    text: 'Only approved and successfully processed documents can answer questions.',
  },
]

export interface UploadLifecycleProps {
  /** Honest statement of what this screen actually does today. */
  note: string
}

export function UploadLifecycle({ note }: UploadLifecycleProps) {
  return (
    <section className="foundation-card upload-lifecycle" aria-labelledby="upload-lifecycle-title">
      <p className="eyebrow">Before it answers a question</p>
      <h2 className="upload-lifecycle-title" id="upload-lifecycle-title">
        How a document becomes knowledge
      </h2>
      <p className="upload-lifecycle-note">{note}</p>
      <ol className="upload-lifecycle-steps">
        {lifecycleSteps.map((step) => (
          <li className="upload-lifecycle-step" key={step.index}>
            <span className="upload-lifecycle-index">{step.index}</span>
            <span className="upload-lifecycle-label">{step.label}</span>
            <span className="upload-lifecycle-text">{step.text}</span>
          </li>
        ))}
      </ol>
    </section>
  )
}
