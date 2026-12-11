$ErrorActionPreference = 'Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)
New-Item -ItemType Directory -Force build | Out-Null
& g++ -O3 -std=c++17 -Wall -Wextra -fopenmp src/taxi.cpp -o build/taxi.exe
if ($LASTEXITCODE -ne 0) { throw 'Serial/OpenMP build failed' }
& g++ -O3 -std=c++17 -Wall -Wextra src/taxi_mpi.cpp -lmsmpi -o build/taxi-mpi.exe
if ($LASTEXITCODE -ne 0) { throw 'MPI build failed; install the MSYS2 UCRT64 msmpi package and Microsoft MPI runtime' }
