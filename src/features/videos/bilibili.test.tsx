// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { parseVideoInput } from './bilibili'
import ManagementPage from '../../pages/ManagementPage'
import { videoService } from '../../services/videoService'
import { authService } from '../../services/authService'
import type { Video } from '../../types'

const bv = 'BV1c22wzkEAb'
const url = 'https://www.bilibili.com/video/' + bv + '/'
const data = {
  bv_number: bv, url, year: 2025, title: '测试演出', description: '舞台简介',
  thumbnail: 'https://i0.hdslb.com/a.jpg', source: 'api' as const,
}

function deferred() {
  let resolve!: (value: typeof data) => void
  const promise = new Promise<typeof data>(done => { resolve = done })
  return { promise, resolve }
}

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  vi.useRealTimers()
})

it('recognizes shared text and keeps BV case and part without tracking data', () => {
  expect(parseVideoInput('【分享标题】 https://m.bilibili.com/video/bv1c22wzkEAb/?p=4&share_source=copy'))
    .toEqual({ bv, url: url + '?p=4', page: 4, shareTitle: '分享标题' })
  expect(parseVideoInput('https://b23.tv/xYz')?.url).toBe('')
  expect(parseVideoInput('av123')?.bv).toBe('')
  for (const input of ['BV123', 'https://example.org/video/' + bv, bv + 'a', 'b23.tv.invalid/a']) {
    expect(parseVideoInput(input)).toBeNull()
  }
})

describe('video management', () => {
  beforeEach(async () => {
    vi.spyOn(authService, 'isAuthenticated').mockReturnValue(true)
    vi.spyOn(authService, 'getCurrentUser').mockResolvedValue({
      id: 'admin', email: '', username: 'admin', role: 'admin', is_staff: true, is_superuser: false,
    })
    render(<ManagementPage />)
    await screen.findByLabelText('从 B 站导入')
  })

  const change = (name: string, value: string) => {
    fireEvent.change(screen.getByLabelText(name), { target: { value } })
  }
  const paste = (value: string) => change('从 B 站导入', value)
  const fill = () => fireEvent.click(screen.getByRole('button', { name: '自动填充' }))

  it('debounces pasted links and preserves manual changes', async () => {
    vi.useFakeTimers()
    const lookup = vi.spyOn(videoService, 'fetchBilibiliMetadata').mockResolvedValue(data)
    paste('BV1x22wzkEAb')
    paste(url)
    change('视频标题 *', '手动标题')
    await act(() => vi.advanceTimersByTimeAsync(500))
    expect(lookup).toHaveBeenCalledTimes(1)
    expect(lookup).toHaveBeenCalledWith(url, expect.any(AbortSignal))
    expect(screen.getByDisplayValue('手动标题')).toBeTruthy()
    expect(screen.getByDisplayValue('舞台简介')).toBeTruthy()
    expect(screen.getByDisplayValue('2025')).toBeTruthy()
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('allows a manual save with the correct part after a failed lookup', async () => {
    vi.spyOn(videoService, 'fetchBilibiliMetadata').mockRejectedValue(new Error('412'))
    const save = vi.spyOn(videoService, 'createVideo').mockResolvedValue({ id: 'saved' } as Video)
    paste('【分享标题】 ' + url + '?share_source=copy&p=2')
    fill()
    await screen.findByText(/可手动填写/)
    expect(screen.queryByRole('dialog')).toBeNull()
    change('年份 *', '2024')
    fireEvent.click(screen.getByRole('button', { name: '添加视频' }))
    await waitFor(() => expect(save).toHaveBeenCalledWith(expect.objectContaining({
      title: '分享标题', url: url + '?p=2', year: 2024, bv_number: bv, event_ids: [],
    })))
    expect(await screen.findByText('视频信息添加成功！')).toBeTruthy()
    expect((screen.getByLabelText('从 B 站导入') as HTMLInputElement).value).toBe('')
  })

  it('ignores late responses to a changed input and a reset', async () => {
    const first = deferred()
    const second = deferred()
    const lookup = vi.spyOn(videoService, 'fetchBilibiliMetadata')
      .mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise)
    paste(url)
    fill()
    paste('BV1x22wzkEAb')
    fill()
    await act(async () => first.resolve(data))
    expect(lookup.mock.calls[0][1]?.aborted).toBe(true)
    expect(screen.queryByDisplayValue('测试演出')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: '重置' }))
    await act(async () => second.resolve(data))
    expect(lookup.mock.calls[1][1]?.aborted).toBe(true)
    expect(screen.queryByDisplayValue('测试演出')).toBeNull()
  })

  it('clears the last result when the BV field changes and keeps manual notes', async () => {
    vi.spyOn(videoService, 'fetchBilibiliMetadata').mockResolvedValue(data)
    paste(url)
    fill()
    await screen.findByDisplayValue('测试演出')
    change('视频描述', '我的备注')
    change('BV号 *', 'BV1x22wzkEAb')
    expect(screen.queryByDisplayValue('测试演出')).toBeNull()
    expect(screen.queryByDisplayValue('2025')).toBeNull()
    expect(screen.getByDisplayValue('我的备注')).toBeTruthy()
  })

  it('shows a link to the existing video and blocks duplicate submits', async () => {
    vi.spyOn(videoService, 'fetchBilibiliMetadata').mockResolvedValue({ ...data, existing_id: 'known' })
    paste(bv)
    fill()
    const existing = await screen.findByRole('link', { name: '查看已收录视频' })
    expect(existing.getAttribute('href')).toBe('/video/known')
    expect((screen.getByRole('button', { name: '添加视频' }) as HTMLButtonElement).disabled).toBe(true)
    vi.spyOn(videoService, 'getVideoById').mockResolvedValue({ ...data, id: 'known', title: '已有视频' } as unknown as Video)
    fireEvent.click(screen.getByRole('button', { name: '编辑已有视频' }))
    expect(await screen.findByDisplayValue('已有视频')).toBeTruthy()
    expect(screen.getByRole('button', { name: '更新视频' })).toBeTruthy()
  })
})
