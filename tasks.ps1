# Windows equivalent of the Makefile: .\tasks.ps1 setup|data|run|excel|memo|test|lint|app|all
param([Parameter(Mandatory = $true)][string]$Target)
$py = ".\.venv\Scripts\python.exe"
switch ($Target) {
    "setup" { py -3.11 -m venv .venv; & $py -m pip install -r requirements.txt }
    "data"  { & $py -m liquiditylens data }
    "run"   { & $py -m liquiditylens run }
    "excel" { & $py -m liquiditylens excel }
    "memo"  { & $py -m liquiditylens memo }
    "test"  { & $py -m pytest -q }
    "lint"  { & $py -m ruff check liquiditylens tests app.py }
    "app"   { & $py -m streamlit run app.py }
    "all"   { & $py -m liquiditylens all }
    default { Write-Output "Unknown target $Target" }
}
