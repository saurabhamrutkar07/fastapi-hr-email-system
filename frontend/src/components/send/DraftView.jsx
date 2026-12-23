import { useState } from 'react'
import { getErrorMessage } from '../../api/client'
import { templatesApi } from '../../api/templates'
import Alert from '../Alert'
import Button from '../Button'
import Field from '../Field'
import Input from '../Input'
import Textarea from '../Textarea'
import { draftTemplate } from './draftTemplate'

// The AI's version with its [cN] marks: each mark is a small label; hover it to see
// the resume piece it came from ([c1] = pieces[0]: N counts from 1, the list from 0).
function Marked({ body, pieces }) {
    return body.split(/(\[c\d+\])/).map((part, i) => {       // "a [c1] b" -> ["a ", "[c1]", " b"]
        const mark = part.match(/^\[c(\d+)\]$/)
        if (!mark) return part                                // plain text stays as it is
        const piece = pieces[Number(mark[1]) - 1]
        return (
            <sup key={i} title={piece ? `${piece.heading ?? 'Resume'}: ${piece.text}` : 'Unknown piece'}
                className="cursor-help font-semibold text-link">
                {part}
            </sup>
        )
    })
}

// A finished draft: its warnings, where each line came from, and an edit box.
// "Use this draft" saves it as a template (greeting + my edits + signature).
export default function DraftView({ draft, job, onUse }) {
    const [subject, setSubject] = useState(draft.subject)
    const [email, setEmail] = useState(draft.email)   // the clean text, without [cN]
    const [saving, setSaving] = useState(false)
    const [saved, setSaved] = useState('')
    const [error, setError] = useState('')

    async function use() {
        setSaving(true)
        setError('')
        try {
            const template = await templatesApi.create(draftTemplate(job, subject, email))
            setSaved(template.name)
            onUse(template)
        } catch (err) {
            setError(getErrorMessage(err))   // e.g. a stray {{ in the text: the server says which line
        } finally {
            setSaving(false)
        }
    }

    return (
        <div className="flex flex-col gap-3">
            {draft.problems.length > 0 && (
                <div className="rounded-lg bg-warn-soft px-3 py-2 text-[13px] text-warn-text">
                    <p className="font-semibold">Check these before you use it</p>
                    <ul className="mt-1 list-disc pl-5">
                        {draft.problems.map((p, i) => <li key={i}>{p}</li>)}
                    </ul>
                </div>
            )}

            <details className="text-[13.5px]">
                <summary className="cursor-pointer font-semibold text-link">Where each line came from</summary>
                <p className="mt-2 whitespace-pre-line leading-relaxed">
                    <Marked body={draft.body} pieces={draft.pieces} />
                </p>
            </details>

            <Field id="draft-subject" label="Subject">
                <Input id="draft-subject" value={subject} maxLength={255} onChange={(e) => setSubject(e.target.value)} />
            </Field>
            <Field id="draft-email" label="Email" hint="“Hi {{ hr_name }},” and your signature are added when it is saved.">
                <Textarea id="draft-email" rows={10} value={email} onChange={(e) => setEmail(e.target.value)} />
            </Field>

            <Alert>{error}</Alert>
            <Alert tone="success">{saved && `Saved as the template “${saved}” and picked below.`}</Alert>
            <div>
                <Button loading={saving} onClick={use} disabled={Boolean(saved) || !subject.trim() || !email.trim()}>
                    Use this draft
                </Button>
            </div>
        </div>
    )
}