Write-Host "Starting NEXUS RFID INTELLIGENCE..." -ForegroundColor Cyan

# Start Backend (:8000) in a new window
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd 'C:\Users\moham\nexus-rfid-intelligence\backend'; if (Test-Path '.\.venv\Scripts\Activate.ps1') { . '.\.venv\Scripts\Activate.ps1' }; uvicorn app.main:app --reload --host 127.0.0.1 --port 8000"

# Start Frontend (:3000) in a new window
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd 'C:\Users\moham\nexus-rfid-intelligence'; python -m http.server 3000"

Start-Sleep -Seconds 2
Start-Process "http://localhost:3000"
Write-Host "Both servers started! Dashboard opened at http://localhost:3000" -ForegroundColor Green