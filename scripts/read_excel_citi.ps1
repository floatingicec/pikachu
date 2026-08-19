try {
    $excel = [System.Runtime.InteropServices.Marshal]::GetActiveObject("Excel.Application")
    Write-Output "✅ Attached to Excel! Version: $($excel.Version)"
    Write-Output "Active Workbook: $($excel.ActiveWorkbook.Name)"
    
    foreach ($ws in $excel.ActiveWorkbook.Sheets) {
        Write-Output "`n--- Sheet: $($ws.Name) ---"
        $range = $ws.UsedRange
        $arr = $range.Value2
        if ($arr -ne $null) {
            $rows = 0
            $cols = 0
            if ($arr -is [System.Array]) {
                $rows = $arr.GetLength(0)
                $cols = $arr.GetLength(1)
            }
            Write-Output "Dimensions: $rows x $cols"
            
            for ($r = 1; $r -le [Math]::Min($rows, 35); $r++) {
                $vals = @()
                for ($c = 1; $c -le [Math]::Min($cols, 10); $c++) {
                    $item = $arr[$r, $c]
                    if ($item -ne $null) {
                        $vals += [string]$item
                    }
                }
                if ($vals.Count -gt 0) {
                    Write-Output ("Row {0:D2}: {1}" -f $r, ($vals -join " | "))
                }
            }
        } else {
            Write-Output "Cell A1 Text: $($ws.Range('A1').Text)"
            Write-Output "Cell A3 Text: $($ws.Range('A3').Text)"
        }
    }
} catch {
    Write-Output "Error: $($_.Exception.Message)"
}
