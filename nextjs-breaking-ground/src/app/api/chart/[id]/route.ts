import {client} from '@/sanity/client'
import {NextResponse} from 'next/server'

function parseCsv(text: string) {
  const rows: string[][] = []
  let row: string[] = []
  let field = ''
  let quoted = false
  const src = text.replace(/^\uFEFF/, '')
  for (let i = 0; i < src.length; i += 1) {
    const ch = src[i]
    if (quoted) {
      if (ch === '"') {
        if (src[i + 1] === '"') {
          field += '"'
          i += 1
        } else {
          quoted = false
        }
      } else {
        field += ch
      }
    } else if (ch === '"') {
      quoted = true
    } else if (ch === ',') {
      row.push(field)
      field = ''
    } else if (ch === '\n' || ch === '\r') {
      if (ch === '\r' && src[i + 1] === '\n') i += 1
      row.push(field)
      field = ''
      if (row.some((cell) => cell.trim() !== '')) rows.push(row)
      row = []
    } else {
      field += ch
    }
  }
  if (field.length || row.length) {
    row.push(field)
    if (row.some((cell) => cell.trim() !== '')) rows.push(row)
  }
  return rows
}

export async function GET(
  request: Request,
  {params}: {params: Promise<{id: string}>}
) {
  const {id} = await params
  if (!id) {
    return NextResponse.json({error: 'Missing chart ID'}, {status: 400})
  }

  try {
    const doc = await client.fetch(`*[_id == $id && _type == "chartData"][0]{
      chartType, rootName, xField, yFields, seriesConfig, colors, posterTheme,
      animationDuration, chartTitle, caption, xLabel, yLabel,
      showAxis, showTicks, tickCount, numberFormat, showLegend,
      dataFile{asset->{url}}
    }`, {id})

    if (!doc) {
      return NextResponse.json({error: 'Chart not found'}, {status: 404})
    }

    // Fetch and parse CSV server-side to avoid CORS
    const url: string | undefined = doc?.dataFile?.asset?.url
    let csvData: Array<Record<string, string>> = []
    
    if (url) {
      try {
        const parsedUrl = new URL(url)
        if (parsedUrl.protocol !== 'https:' || parsedUrl.hostname !== 'cdn.sanity.io') {
          return NextResponse.json({error: 'Chart asset URL not allowed'}, {status: 400})
        }

        const csvResponse = await fetch(parsedUrl.toString())
        if (csvResponse.ok) {
          const csvText = await csvResponse.text()
          const table = parseCsv(csvText)
          const headers = (table[0] || []).map((h) => h.trim())
          csvData = table.slice(1).map((cols) => {
            const obj: Record<string, string> = {}
            headers.forEach((h, i) => (obj[h] = (cols[i] ?? '').trim()))
            return obj
          })
        }
      } catch (csvError) {
        console.error('Error fetching CSV:', csvError)
      }
    }

    return NextResponse.json({
      ...doc,
      csvData, // Include parsed CSV data
    })
  } catch (error) {
    console.error('Error fetching chart:', error)
    return NextResponse.json({error: 'Failed to fetch chart'}, {status: 500})
  }
}

