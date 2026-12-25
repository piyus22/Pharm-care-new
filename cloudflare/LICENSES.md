# Parts of this site made by others

| Part | License | Source |
|---|---|---|
| Beagle 5.4 (22Jul22.46e), changed | GPL-3.0 | https://faculty.washington.edu/browning/beagle/b5_4.html |
| PyPGx and pypgx-bundle | MIT | https://github.com/sbslee/pypgx |
| fuc | MIT | https://github.com/sbslee/fuc |
| Pyodide | MPL-2.0 | https://github.com/pyodide/pyodide |
| CheerpJ, loaded from its own address | Community license | https://cheerpj.com |
| CPIC guideline text | CC0 | https://cpicpgx.org |
| Reference panel | 1000 Genomes Project | https://www.internationalgenome.org |

Python packages inside `engine/*/pyodide/` carry their own license files.

## The change to Beagle

One class, `main/WindowWriter`, writes its output through
`pharmcare.AppendStream` instead of `java.io.FileOutputStream`, because the
browser's Java starts an appending stream at the wrong end of the file. The
source of the new class and the script that applies the change are in this
folder. Beagle's own source is at the address above.
