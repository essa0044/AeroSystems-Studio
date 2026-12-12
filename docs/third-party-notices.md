# Licences and notices

The project owner has yet to select a licence for AeroSystems Studio’s own code. The following notices identify the data and software used in the current desktop checkout.

## Wind-tunnel measurements

The Eppler E387 measurements in `aerostudio/data/uiuc_e387/E387C.DRG` were produced by the UIUC Low-Speed Airfoil Test Program. They are from *Summary of Low-Speed Airfoil Data*, volume 3, by Christopher A. Lyon, Andy P. Broeren, Philippe Giguère, Ashok Gopalarathnam and Michael S. Selig. The archive supplies GPL version 2 and accompanying conditions on attribution, copying and distribution. The original measurements and all three accompanying notices are available offline. [Original measurements](../aerostudio/data/uiuc_e387/E387C.DRG) · [Copyright and use conditions](../aerostudio/data/uiuc_e387/README03.TXT) · [GPL text](../aerostudio/data/uiuc_e387/GPL.TXT) · [UIUC manifesto](../aerostudio/data/uiuc_e387/MANIFEST.TXT) · [UIUC archive](https://m-selig.ae.illinois.edu/pd.html)

## Installed dependencies

- **Qt, PySide6 Essentials and shiboken6** provide the desktop interface and Python bindings. The pinned PySide6 Essentials and shiboken6 wheels list LGPL-3.0-only, GPL-2.0-only or GPL-3.0-only. Qt documents the licensing of its modules and bundled third-party components separately. [Qt for Python licences](https://doc.qt.io/qtforpython-6/licenses.html) · [Qt licensing](https://doc.qt.io/qt-6/licensing.html)
- **JSBSim** supplies the flight dynamics engine and Cessna model. The distribution includes the GNU Lesser General Public License version 2.1 text. Model files also carry their own attribution. [Engine licence](https://github.com/JSBSim-Team/jsbsim/blob/v1.3.3/COPYING) · [C172P model](https://github.com/JSBSim-Team/jsbsim/blob/v1.3.3/aircraft/c172p/c172p.xml)
- **NumPy** uses the BSD 3-Clause licence. Its binary distributions include additional component licences and notices, which are supplied in the installed distribution’s licences directory. [NumPy licence](https://numpy.org/doc/stable/license.html)
