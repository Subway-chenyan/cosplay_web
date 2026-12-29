import { useEffect, useRef, useState } from 'react'
import { videoService } from '../../services/videoService'
import type { Video } from '../../types'
import { normalizeBv, parseVideoInput, videoUrl } from './bilibili'

type Field = 'title' | 'description' | 'year' | 'thumbnail'
type Notice = { text: string; warning?: boolean; duplicate?: string }
const empty = {
  title: '', description: '', thumbnail: '', year: '',
  url: '', bv_number: '', group: '', competition: '',
}

export function useVideoDraft() {
  const [form, setForm] = useState(empty)
  const [input, setInput] = useState('')
  const [notice, setNotice] = useState<Notice | null>(null)
  const [busy, setBusy] = useState(false)
  const timer = useRef<ReturnType<typeof setTimeout>>()
  const request = useRef<AbortController>()
  const edited = useRef(new Set<Field>())
  const editing = useRef<Video>()

  function cancel() {
    clearTimeout(timer.current)
    request.current?.abort()
  }
  useEffect(() => () => {
    clearTimeout(timer.current)
    request.current?.abort()
  }, [])

  function reset(group = '', video?: Video) {
    cancel()
    editing.current = video
    edited.current.clear()
    setInput(video?.url || '')
    setBusy(false)
    setNotice(null)
    setForm(video ? {
      bv_number: video.bv_number, url: video.url || '', title: video.title,
      year: video.year?.toString() || '', description: video.description || '',
      thumbnail: video.thumbnail || '', group: video.group || '', competition: video.competition || '',
    } : { ...empty, group })
  }

  function edit(field: Field, value: string) {
    edited.current.add(field)
    setForm(prev => ({ ...prev, [field]: value }))
  }

  // Clear fields filled by a previous lookup, never the user's own edits.
  function setSource(bv: string, url: string, shareTitle = '') {
    const keep = new Set(edited.current)
    setForm(prev => {
      const changed = prev.bv_number !== bv || !bv
      return {
        ...prev, bv_number: bv, url,
        title: keep.has('title') ? prev.title : shareTitle || (changed ? '' : prev.title),
        description: changed && !keep.has('description') ? '' : prev.description,
        thumbnail: changed && !keep.has('thumbnail') ? '' : prev.thumbnail,
        year: changed && !keep.has('year') ? '' : prev.year,
      }
    })
  }

  function changeBv(value: string) {
    cancel()
    setBusy(false)
    setNotice(null)
    const bv = normalizeBv(value)
    const page = bv === form.bv_number ? parseVideoInput(form.url)?.page : 1
    const url = bv ? videoUrl(bv, page) : ''
    setInput(url)
    setSource(bv || value.trim(), url)
    if (url) timer.current = setTimeout(() => fetchDetails(url), 450)
  }

  async function fetchDetails(value = input) {
    cancel()
    const parsed = parseVideoInput(value)
    if (!parsed) {
      setBusy(false)
      setNotice({ text: '请检查链接，或直接输入完整的 12 位 BV 号。', warning: true })
      return
    }
    const controller = new AbortController()
    request.current = controller
    setBusy(true)
    setNotice(null)
    try {
      const data = await videoService.fetchBilibiliMetadata(value.trim(), controller.signal)
      if (controller.signal.aborted) return
      if (data.existing_id && data.existing_id !== editing.current?.id) {
        setForm(prev => ({ ...prev, bv_number: data.bv_number, url: data.url }))
        setNotice({ text: '这个 BV 号已收录，请勿重复添加。', warning: true, duplicate: data.existing_id })
        return
      }
      const protectedFields = new Set(edited.current)
      setForm(prev => ({
        ...prev, bv_number: data.bv_number, url: data.url,
        title: protectedFields.has('title') ? prev.title : data.title || prev.title,
        description: protectedFields.has('description') ? prev.description : data.description || prev.description,
        thumbnail: protectedFields.has('thumbnail') ? prev.thumbnail : data.thumbnail || prev.thumbnail,
        year: protectedFields.has('year') ? prev.year : data.year?.toString() || prev.year,
      }))
      setNotice(data.warning ? { text: data.warning, warning: true } : {
        text: (data.source === 'page' ? '已从视频页面提取信息。' : '已提取视频信息。') +
          (protectedFields.size ? '已保留手动修改。' : '') + '请核对演出年份。',
      })
    } catch (error: unknown) {
      if (controller.signal.aborted) return
      const status = (error as { response?: { status?: number } }).response?.status
      const text = status === 401 || status === 403
        ? '请使用有视频管理权限的账号登录。'
        : parsed.bv ? '已识别 BV 号，暂时无法获取详情。可手动填写标题和年份后保存。'
          : '暂时无法解析，请在 B 站打开视频后复制完整的 BV 链接。'
      setNotice({ text, warning: true })
    } finally {
      if (!controller.signal.aborted) setBusy(false)
    }
  }

  function changeInput(value: string) {
    cancel()
    setInput(value)
    setNotice(null)
    setBusy(false)
    const parsed = parseVideoInput(value)
    setSource(parsed?.bv || '', parsed?.url || '', parsed?.shareTitle)
    if (parsed) timer.current = setTimeout(() => fetchDetails(value), 450)
  }

  function stop() {
    cancel()
    setBusy(false)
  }

  return { form, setForm, input, busy, notice, changeInput, changeBv, edit, fetchDetails, reset, cancel: stop }
}
