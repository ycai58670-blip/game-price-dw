import React, { useEffect, useRef } from 'react'
import { init, use } from 'echarts/core'
import { ScatterChart, LineChart } from 'echarts/charts'
import { GridComponent, TooltipComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
use([GridComponent, TooltipComponent, ScatterChart, LineChart, CanvasRenderer])
// 日期之间的空缺会断开，避免把缺失记录当作连续观测。
export default function Trend({ data, prices = true }) {
  const el = useRef()
  useEffect(() => {
    const c = init(el.current)
    const points = data.map((d) => [
      Date.parse(d.date),
      prices ? d.price : d.value,
    ])
    const series = []
    points.forEach((p, i) => {
      if (i && p[0] - points[i - 1][0] > 36 * 3600 * 1000)
        series.push([p[0] - 1, null])
      series.push(p)
    })
    c.setOption({
      animation: false,
      useUTC: true,
      grid: { top: 16, left: 8, right: 30, bottom: 6, containLabel: true },
      tooltip: {
        trigger: 'item',
        renderMode: 'richText',
        formatter: (p) =>
          new Date(p.value[0]).toISOString().slice(0, 10) +
          '   ' +
          (prices ? '$' + p.value[1].toFixed(2) : p.value[1] + ' 条'),
      },
      xAxis: {
        type: 'time',
        splitNumber: 5,
        axisLabel: {
          color: '#98a9c1',
          formatter: '{MM}/{dd}',
          hideOverlap: true,
        },
        axisLine: { show: false },
      },
      yAxis: {
        type: 'value',
        scale: true,
        minInterval: prices ? 0.01 : 1,
        axisLabel: {
          color: '#98a9c1',
          formatter: (n) => (prices ? '$' : '') + n,
        },
        splitLine: { lineStyle: { color: '#24334a', type: 'dashed' } },
      },
      series: [
        {
          type: 'line',
          connectNulls: false,
          symbol: 'circle',
          symbolSize: 7,
          showAllSymbol: true,
          itemStyle: { color: '#5ee6be' },
          lineStyle: { width: 2 },
          data: series,
        },
      ],
    })
    const ro = new ResizeObserver(() => c.resize())
    ro.observe(el.current)
    return () => {
      ro.disconnect()
      c.dispose()
    }
  }, [data, prices])
  return (
    <div
      ref={el}
      className="chart"
      role="img"
      aria-label={prices ? '\u5386\u53f2\u4ef7\u683c\u8d8b\u52bf\u56fe' : '\u6bcf\u65e5\u62a5\u4ef7\u6570\u91cf'}
    />
  )
}
