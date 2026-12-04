import { FileText, RefreshCw, Trash2, Upload } from 'lucide-react'
import { useEffect, useState } from 'react'
import { SubjectPicker } from '../../components/Domain'
import { Alert, Badge, Button, Card, CardBody, CardHeader, EmptyState, Field, Input, Loading, PageHeader, Select } from '../../components/ui'
import { useAuth } from '../../context/AuthContext'
import { useApi } from '../../hooks/useApi'
import { Documents, errorMessage } from '../../services/api'
import { fmtDate } from '../../utils/format'

const STATUS = { ready: 'emerald', processing: 'amber', failed: 'rose' }

export default function TeacherDocuments() {
  const { user } = useAuth()
  const [subjectId, setSubjectId] = useState('')
  const [filter, setFilter] = useState('')
  const { data, loading, error, reload } = useApi(() => Documents.list(filter || undefined), [filter])
  const [file, setFile] = useState(null)
  const [title, setTitle] = useState('')
  const [docType, setDocType] = useState('notes')
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState(null)

  const processing = data?.some((d) => d.status === 'processing')
  useEffect(() => {
    if (!processing) return
    const t = setInterval(reload, 4000)
    return () => clearInterval(t)
  }, [processing, reload])

  const upload = async (e) => {
    e.preventDefault()
    if (!file) return
    setBusy(true)
    setMsg(null)
    const form = new FormData()
    form.append('subject_id', subjectId)
    form.append('title', title)
    form.append('doc_type', docType)
    form.append('file', file)
    try {
      await Documents.upload(form)
      setMsg({ tone: 'success', text: 'Uploaded. The document is being extracted, chunked and embedded — status updates automatically.' })
      setFile(null)
      setTitle('')
      e.target.reset()
      reload()
    } catch (e2) { setMsg({ tone: 'error', text: errorMessage(e2) }) } finally { setBusy(false) }
  }
  const remove = async (d) => {
    if (!window.confirm(`Delete "${d.title}"? It will be removed from the vector index too.`)) return
    try { await Documents.remove(d.id); reload() } catch (e) { setMsg({ tone: 'error', text: errorMessage(e) }) }
  }

  return (
    <>
      <PageHeader title="Course Materials" subtitle="Uploaded documents power the RAG pipeline: PyMuPDF extraction → chunking → embeddings (ChromaDB) + BM25 → hybrid retrieval." />
      <div className="grid gap-5 lg:grid-cols-3">
        <Card>
          <CardHeader title="Upload document" icon={Upload} />
          <CardBody>
            <form onSubmit={upload} className="space-y-3">
              {msg && <Alert tone={msg.tone}>{msg.text}</Alert>}
              <Field label="Subject"><SubjectPicker value={subjectId} onChange={setSubjectId} scope={user.role === 'admin' ? 'all' : 'mine'} /></Field>
              <Field label="Title (optional)"><Input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={200} /></Field>
              <Field label="Type"><Select value={docType} onChange={(e) => setDocType(e.target.value)}>
                {['notes', 'syllabus', 'textbook', 'slides', 'reference', 'other'].map((t) => <option key={t} value={t}>{t}</option>)}
              </Select></Field>
              <Field label="File" hint="PDF, TXT or MD · max 20 MB · scanned PDFs need OCR first">
                <input type="file" accept=".pdf,.txt,.md" required onChange={(e) => setFile(e.target.files[0])}
                  className="block w-full text-sm file:mr-3 file:rounded-lg file:border-0 file:bg-navy-50 file:px-3 file:py-2 file:text-navy-700" />
              </Field>
              <Button type="submit" icon={Upload} loading={busy} disabled={!subjectId || !file}>Upload & index</Button>
            </form>
          </CardBody>
        </Card>
        <Card className="lg:col-span-2">
          <CardHeader title="Documents" icon={FileText}
            action={<div className="flex gap-2"><SubjectPicker value={filter} onChange={setFilter} allowEmpty scope={user.role === 'admin' ? 'all' : 'mine'} className="w-48 text-xs" />
              <Button variant="ghost" size="sm" icon={RefreshCw} onClick={reload} /></div>} />
          <CardBody>
            <Alert>{error}</Alert>
            {loading ? <Loading /> : !data?.length ? <EmptyState icon={FileText} title="No documents yet" message="Upload notes or a syllabus so explanations and assignments are grounded in your material." /> : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead><tr className="text-left text-xs text-slate-500"><th className="py-2">Title</th><th>Subject</th><th>Type</th><th>Status</th><th>Pages / chunks</th><th>Uploaded</th><th /></tr></thead>
                  <tbody>
                    {data.map((d) => (
                      <tr key={d.id} className="border-t border-slate-100 align-top">
                        <td className="py-2"><p className="font-medium">{d.title}</p><p className="text-xs text-slate-400">{d.filename}</p></td>
                        <td>{d.subject_name}</td><td>{d.doc_type}</td>
                        <td><Badge tone={STATUS[d.status]}>{d.status}</Badge>{d.error && <p className="text-xs text-rose-600 mt-1 max-w-48">{d.error}</p>}</td>
                        <td>{d.page_count ?? '—'} / {d.chunk_count ?? '—'}</td>
                        <td className="text-xs">{fmtDate(d.created_at)}</td>
                        <td><Button size="sm" variant="ghost" icon={Trash2} onClick={() => remove(d)} /></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </CardBody>
        </Card>
      </div>
    </>
  )
}
