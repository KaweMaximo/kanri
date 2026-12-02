# ============================================================================
#  start.ps1 - sobe o Kanri Console no Windows (equivalente ao start.sh)
# ============================================================================
#  Uso, a partir da raiz do projeto:
#      .\start.ps1                       # sobe e abre o navegador
#      .\start.ps1 --port 9000           # outra porta HTTP
#      .\start.ps1 --serial COM3         # forca a porta serial
#      .\start.ps1 --no-browser
#
#  Qualquer argumento e repassado ao server.py.
#
#  Se o Windows recusar com "a execucao de scripts foi desabilitada", veja
#  CONTRIBUTING.md (secao Windows). Para rodar uma vez sem mudar nada:
#      powershell -ExecutionPolicy Bypass -File .\start.ps1
#
#  O trabalho deste script e um so: achar um Python que tenha `pyserial`.
#
#  Este arquivo e ASCII puro de proposito: o Windows PowerShell 5.1 le
#  script sem BOM como ANSI, e acento viraria lixo na tela.
# ============================================================================
# 'Continue', e nao 'Stop': no PowerShell 5.1, um programa externo que escreve
# no stderr (o Python sem pyserial, ao testar um candidato) viraria um erro
# fatal com 'Stop' - e o script morreria no primeiro candidato ruim.
$ErrorActionPreference = 'Continue'

$Raiz     = $PSScriptRoot
$Servidor = Join-Path $Raiz 'tools\kanri-console\server.py'

if (-not (Test-Path $Servidor)) {
    Write-Error "nao encontrei $Servidor"
    exit 1
}

function Test-Pyserial([string] $Python) {
    if (-not $Python -or -not (Test-Path $Python)) { return $false }
    # O "python.exe" de WindowsApps e um atalho de 0 bytes que abre a
    # Microsoft Store. Ele nao e um Python: pular, em vez de abrir a loja.
    if ($Python -like '*\WindowsApps\*') { return $false }
    & $Python -c 'import serial' 2>$null
    return ($LASTEXITCODE -eq 0)
}

$Candidatos = @(
    # 1. O venv da extensao PlatformIO do VS Code: sempre tem pyserial.
    (Join-Path $env:USERPROFILE '.platformio\penv\Scripts\python.exe')
)
# 2. O launcher `py` do python.org, que sabe onde cada versao instalada esta.
$Py = Get-Command py -ErrorAction SilentlyContinue
if ($Py) {
    $Caminho = & $Py.Source -3 -c 'import sys; print(sys.executable)' 2>$null
    if ($LASTEXITCODE -eq 0 -and $Caminho) { $Candidatos += $Caminho.Trim() }
}
# 3. Qualquer python/python3 no PATH (o filtro acima descarta o da Store).
foreach ($Nome in 'python', 'python3') {
    foreach ($Cmd in @(Get-Command $Nome -All -ErrorAction SilentlyContinue)) {
        $Candidatos += $Cmd.Source
    }
}

$Python = $null
foreach ($Candidato in $Candidatos) {
    if (Test-Pyserial $Candidato) { $Python = $Candidato; break }
}

if (-not $Python) {
    Write-Host @'

  X Nenhum Python com `pyserial` encontrado.

  O pyserial vem junto com o PlatformIO. Se voce ainda nao instalou, veja a
  secao "Windows" do CONTRIBUTING.md. Resumo:

      winget install --id Python.Python.3.12 -e --source winget
      python -m pip install --user pyserial

  Depois, feche e abra o PowerShell para ele enxergar o novo PATH.

'@ -ForegroundColor Yellow
    exit 1
}

Write-Host 'Kanri Console'
Write-Host "  python : $Python"
& $Python $Servidor @args
exit $LASTEXITCODE
