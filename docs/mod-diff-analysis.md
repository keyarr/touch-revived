# Analise comparativa: PS Touch 1.7.7 original vs mod coolapk

Analise estatica, somente leitura, realizada em 2026-11-29. Nenhum APK foi executado, nenhum dispositivo foi usado e nenhuma rede foi contactada pelos artefatos analisados. O objetivo foi comparar os dois APKs (reverse engineering) para entender o que mudou nas tres features anunciadas do mod: canvas/import maior, mais camadas em 4K e zoom ampliado.

Toda conclusao abaixo vem de inspecao de bytes, manifests, bytecode ABC (AS3), DEX e binarios ELF. Onde a evidencia e indireta, marco INFERIDO ou NAO VERIFICADO. Onde a busca nao encontrou nada, digo explicitamente que se trata de busca negativa, nao de prova de ausencia.

## 1. Identidade

| Campo | Original | Mod |
| --- | --- | --- |
| Arquivo | `air.com.adobe.pstouch_1.7.7-1007007_minAPI12(armeabi-v7a)(nodpi)_apkmirror.com.apk` | `Ps touch 1.7.7 coolapk patch.apk` |
| SHA-256 | `836e6b3ec0cf37392257eb8efcdb7cce7d521385c7d4f698302742d214bce20f` | `e5b0d8b354bd5d1c2dea23f031bf58ab34f61b022e77de4326b6ae5b7822b2a3` |
| Entradas ZIP | 416 | 428 |
| Certificado Owner | `CN=Adobe Systems Incorporated, OU=Adobe Touch Tools, O=Adobe Systems Incorporated, L=San Jose, ST=California, C=US` | `CN=watanaberika, C=CN` |
| Certificado serial | `4e94134` | `62cd5e40` |
| Validade | 2011-10-11 a 2039-02-26 | 2023-08-10 a 2048-08-03 |
| Certificado SHA-256 | `A5:1D:CC:B1:A7:A0:DA:2C:24:F5:1C:33:4D:A5:78:C7:1E:1F:C5:12:82:98:3D:1D:C7:8A:79:38:76:E6:4E:7F` | `A2:0A:20:85:12:45:1D:96:BA:B5:2A:A4:78:BC:5B:10:65:9D:96:A6:27:03:5F:3E:17:F3:72:0C:65:A1:0F:D1` |
| Algoritmo / chave | SHA1withRSA, RSA 2048 | SHA256withRSA, RSA 2048 |
| package | `air.com.adobe.pstouch` | `air.com.adobe.pstouch` |
| versionCode | `1007007` | `1007007` |
| versionName | `1.7.7` | `1.7.7-re` |
| minSdk | 12 | 12 |
| targetSdk | 12 | 25 |
| label | `PS Touch` | `PS Touch` |
| main activity | `air.com.adobe.pstouch.AppEntry` | `air.com.adobe.pstouch.AppEntry` |
| Componentes extras | nenhum | `com.natsuha.PermissionActivity`, `bin.mt.file.content.MTDataFilesWakeUpActivity`, provider `bin.mt.file.content.MTDataFilesProvider`, permissao `MANAGE_DOCUMENTS` |
| Permissoes | CAMERA, ACCESS_WIFI_STATE, ACCESS_NETWORK_STATE, WRITE_EXTERNAL_STORAGE, INTERNET, WAKE_LOCK | as mesmas 6 |
| Esquema de assinatura | apenas v1 (`META-INF/ATTOOLS.RSA` / `.SF`) | v1 + v2 + v3 (`META-INF/CERT.RSA` / `.SF`, APK Signing Block com IDs `0x7109871a` e `0xf05368c0`) |
| Timestamps das entradas | 2014-2015 | placeholders 1980/1981 e datas ate 2025-11-22 |
| `resources.arsc` | deflate | stored |
| Campos extra de padding | ausentes | presentes em centenas de entradas |

**Mesma base? SIM.** Das 402 entradas presentes nos dois APKs, 385 sao byte-identicas, incluindo as libs e os assets principais. Isso inclui o proprio `assets/TTPixel.swf`, que e o mesmo arquivo base com um numero pequeno de trechos alterados, e nao um artefato novo. As mudancas de assinatura, de `targetSdk`, de timestamps e o APK Signing Block explicam-se como reempacotamento. O `classes.dex` cresce por conta de `android/support` e o SWF e recompilado no lugar. Nao ha indicio de build independente.

Uma ressalva importante: a presenca de centenas de strings de debug (`TTEditorView.as$899`, `_loc10_`), de +333 multinames, +8 namespaces e de opcode de debug `0xEF` em massa sugere fortemente recompilacao de AS3 decompilado. Isso e inferencia, nao fato diretamente observavel no resultado final, e nao me permite nomear a ferramenta usada com seguranca.

## 2. Inventario de diferencas

### Entradas comuns divergentes (17)

| Caminho | Tamanho orig | Tamanho mod | SHA orig | SHA mod |
| --- | --- | --- | --- | --- |
| `AndroidManifest.xml` | 8712 | 10748 | `89bbec82826830ef8f6614d363baa40c8d3b0abcb796f7e12a0c8604d190d24f` | `ecb3ca273696e72de1559f69f1b5443e0d237a53162a5e7990e60ea51c62e996` |
| `META-INF/MANIFEST.MF` | 46451 | 47389 | `1482e6ce838f44c9dbdd77296462be15fb9a1d04e094d75073b3555663347e71` | `eed27342ccd0165d42d14251ba44e392e608cf59ba33c2584743083338963956` |
| `assets/CABConfig.xml` | 979 | 1025 | `418dd46803ce0a1ca20a56c1c9e87caaa441e3aab5c4a716bc0cde4aa77207aa` | `923ba5930c4cfdb2a1d97916695efc352a5cecc4a45aa9f61b2bf584c669deb2` |
| `assets/TTPixel.swf` | 6580191 | 6587910 | `d2c0e29f9229065da709f9955802c0358ec5ed59034d496c5e0c20505c458c46` | `6f58ab5eeacc128cf048c0ce603ebdec0727787545fe094abb2267dbf05cebc8` |
| `assets/resource/application/about.txt` | 681 | 1011 | `0672751425a9dc125c7291a665b0ee5141fc29607dbd8a947c57cce736f2140b` | `bb1db7826696f7adb78531e4e412073e0feb47f6d228c41c168d5fb1dc70de0e` |
| `classes.dex` | 876164 | 4454248 | `820d4339c13b31497962c3c256f34e672de79fb1189b9e272afce9c40440d9b8` | `4bf0ee0cfec1daa97159e942e6f673c42360d4a61b85c6a3d097bcf2339cdba4` |
| `lib/armeabi-v7a/libCore.so` | 18675452 | 24916940 | `2234e7c590a3a833aa0c6b3d1f8348187f7753069bff204f7cca16ced572a9fb` | `46423e8b5519497728f97a8e3add511632842a7d66e1792c702f734d8aaf72a8` |
| `lib/armeabi-v7a/libTTPixelExtensionAndroid.so` | 2322840 | 1924664 | `5813b47cd3696b11f456f7737edb8c77838cfc4005066388e5f717d3a6a82fd3` | `82167dba222c2f397dfb7aa977ec69f945643b12e267444702ed8987120ebace` |
| `lib/armeabi-v7a/libair.com.adobe.cc.sync.SyncEngine.so` | 16392 | 379076 | `9687bbdf4a333f2ce2d8ce8083f82812f3739616f252a45f82931a057f77b4c4` | `a21efa76f7cac9fd17f739c6971fed3d85109de85d0562195ff85bc08fd7940c` |
| `lib/armeabi-v7a/libsibsynclib.so` | 2332068 | 2751004 | `a46a02289ba47b1bdbd24141112fc84c8624d261efbf699c9480c306d87279e2` | `19516081daaaab54e22bc689a29dc9615d10ddbe514cbee096eb1f82f8f32264` |
| `lib/armeabi-v7a/libysshared.so` | 843731 | 275688 | `b943b7e7631b4ef047f2eeeef6c50ff77dd6756c66f9eb7954a3e846f387b69c` | `fe78f48bb7409b4809e1a46987e17ea225463e8c6cc2968c18fa427289dad1d8` |
| `res/layout/expandable_chooser_row.xml` | 1132 | 1132 | `009ba762d44ece3d29e39a3f0a52053c19f5f8941d1a08d8e7dd6c346e9e899e` | `54aa54edc410654c2d1b6bea9a9160aeb72c1d03c014c0910c3240b2ff24d850` |
| `res/layout/expandable_multiple_chooser_row.xml` | 1428 | 1428 | `9453cb3d1bc71ded95437fb6afe25dbe36c38d13b8fc8de8e2f58dd5f952a460` | `4ef590be842f99c40e2dbb144f28914908d8920df163f4bff7cbe930fc71742e` |
| `res/layout/main.xml` | 2048 | 2048 | `4657ff6a62c293ea7b02bf213e4ec98e507f4e9934b6bd33ecabab71907420b2` | `87de6e959bd80a02f32de9bf21a6d865145a83cd69a6ee3f996aa9e8c0afef09` |
| `res/layout/multiple_file_selection_panel.xml` | 856 | 856 | `19e123a91105256ae37aaea595285b154d8a298328e5aecdaa076b32359fdb61` | `cb6d0fb58a6ba9ed955fbf9f5c7ac7253610d4068e01db046fc463315b9fee74` |
| `res/layout/ssl_certificate_warning.xml` | 2576 | 2576 | `83362f7d126c6d4b737907181e8f432a8f35725f9afc3ab4932cda295cc3e7f2` | `3ff2a4cf57ce7b269424b9bde6875e78e9d3d539cbbdc4ee55bc6b56d608ba2d` |
| `resources.arsc` | 30092 | 33532 | `a5ed8b0ae45428ae41389e7f5b6f07835cb0fe2ede2ba85ad2bb61dbbaee7220` | `8c7982d3917ceb6169117e7dd0907da0e9c967e03435d182a793f684c6d7bcc8` |

Os cinco XML de layout tem o mesmo tamanho nos dois APKs, mas hash diferente. Isso e compativel com recompilacao dos recursos com um aapt diferente, e nao com edicao de conteudo. Nao comparei os binaries XML resultantes.

### Entradas exclusivas do original (14)

- `META-INF/ATTOOLS.RSA`
- `META-INF/ATTOOLS.SF`
- `assets/resource/application/uifonts/zh-CN/font.zstrings`
- `assets/resource/application/uifonts/zh-TW/font.zstrings`
- `assets/resource/application/zh-CN/application.zstrings`
- `assets/resource/application/zh-TW/application.zstrings`
- `res/drawable-hdpi/home.png`
- `res/drawable-hdpi/icon.png`
- `res/drawable-ldpi/icon.png`
- `res/drawable-mdpi/icon.png`
- `res/drawable-xhdpi/icon.png`
- `res/drawable-xhdpi/ouya_icon.png`
- `res/drawable-xxhdpi/icon.png`
- `res/drawable-xxxhdpi/icon.png`

### Entradas exclusivas do mod (26)

- `META-INF/CERT.RSA`
- `META-INF/CERT.SF`
- `assets/DroidSansFallback.ttf`
- `assets/resource/application/uifonts/zh/font.zstrings`
- `assets/resource/application/zh/application.zstrings`
- `assets/resource/cab/fonts/zh/fonts.swf`
- `classes2.dex`
- `lib/armeabi-v7a/libc++.so`
- `lib/armeabi-v7a/libc++_shared.so`
- `lib/armeabi-v7a/libsome-helper.so`
- `res/drawable-hdpi-v4/logo.png`
- `res/drawable-ldpi-v4/logo.png`
- `res/drawable-mdpi-v4/logo.png`
- `res/drawable-xhdpi-v4/logo.png`
- `res/drawable-xhdpi-v4/ouya_icon.png`
- `res/drawable-xxhdpi-v4/logo.png`
- `res/drawable-xxxhdpi-v4/logo.png`
- `res/drawable/home.png`
- `res/drawable/ic_launcher_background.xml`
- `res/mipmap-anydpi-v26/ic_launcher.xml`
- `res/mipmap-hdpi/ic_launcher.png`
- `res/mipmap-ldpi/ic_launcher.png`
- `res/mipmap-mdpi/ic_launcher.png`
- `res/mipmap-xhdpi/ic_launcher.png`
- `res/mipmap-xxhdpi/ic_launcher.png`
- `res/mipmap-xxxhdpi/ic_launcher.png`

As mudancas de locale (`zh-CN`/`zh-TW` para `zh`), de qualificadores de drawable (`-v4`) e a troca de `icon.png` por `ic_launcher`/`logo` sao congruentes com reempacotamento com um tooling de build diferente. Nao estao ligadas as tres features anunciadas.

## 3. Feature 1: canvas/import maior

**Confianca: ALTA nas constantes.**

### OBSERVADO

No ABC de `assets/TTPixel.swf`, no `#static_init` de `TTModel`:

| Constante | Original | Mod |
| --- | --- | --- |
| `DEFAULT_IMPORT_PIXEL_LIMIT` | 2048 | 8192 |
| `PIXEL_LIMIT_PER_AXIS` | 4096 | 8192 |
| `BIG_MODE_DIMENSION` | 2048 | 8192 |
| `PIXEL_MINIMUM_PER_AXIS` | 10 | 10 (inalterado) |

`getMaxPixelCount()` teve os tres retornos alterados: `39923712`, `83886080` e `31961088` passaram todos a `167772160` (`0x0A000000`). A sequencia de opcode e identica; so o `pushint` mudou, com opcode de debug `0xEF` extra. O ultimo elemento de `cMegaPixelArray` passou de `4000` para `8190`. O int pool ganhou `768`, `8192`, `96` e `167772160`.

Codigo de referencia: `getMaxPixelCount()` retorna `39923712` se `ramKilobytes > 550000`, `83886080` se `<= 0`, e `31961088` no caso tipico.

Arquivos de referencia:
- `/home/erick/Documentos/projetos/at64/psccrevived/build/ps-touch-1.7.7-arm64/as3-export/scripts/com/adobe/ttpixel/editor/app/TTModel.as:38,40,44,385-394`
- `/home/erick/Documentos/projetos/at64/psccrevived/build/ps-touch-1.7.7-arm64/as3-export/scripts/com/adobe/ttpixel/editor/gallery/ui/TTGallerySettingsPanelModule.as:25`

### INFERIDO

O orcamento de pixels por documento e o limite por eixo foram elevados. Isso permite canvas e importacao maiores, incluindo a opcao de import ate 8190 px. A capacidade real de criar e editar em 8192 px nao foi testada.

Ha uma inconsistencia real no mod: os rotulos de megapixels nao acompanharam os valores. `cMegaPixelNames` continua com `"3 MP ... 12 MP"` enquanto o ultimo valor virou `8190` (cerca de 67 MP). A interface vai exibir um rotulo errado para a opcao nova.

### NAO VERIFICADO

`inSampleSize`, downscale, `TTImageInfo`, `TTGalleryImageLoader` e `TTFileUtils` nao existem no SWF nem na exportacao AS3 de referencia. O caminho de decodificacao pode estar no DEX ou nos nativos, mas nao encontrei evidencia que ligue isso as constantes alteradas.

## 4. Feature 2: mais camadas em 4K

**Confianca: ALTA no mecanismo, MEDIA na abrangencia.**

### OBSERVADO

`TTModel::maxLayers()` e `TTLayerUtils::canCreateNewLayer()` tem bytecode byte-identico entre original e mod (hash `8aff7c65...` identico). Nao existe constante `4` hardcoded em metodo de camadas.

Na variante correta `ps-touch-1.7.7-arm64`, `maxLayers()` nao tem `param1` e o divisor e exatamente `iWidth*iHeight`:

```
return Math.min(Math.floor(getMaxPixelCount()/(iWidth*iHeight)), 20)
```

A variante `ps-touch-android16-arm64` tem `maxLayers(param1:Number=1)` com divisor `iWidth*iHeight*param1` e `securityFactor` de `1.1`/`2.5`. Nao usei essa variante no calculo.

### INFERIDO

Consequencia direta da Feature 1, condicional ao tier de RAM: o numero `4` so emerge quando `ramKilobytes > 550000`, o tier de RAM alta. As contas com o teto de 20 camadas:

| Dimensao | Pixels | Original (RAM alta) | Original (RAM <= 0) | Original (tipico) | Mod (qualquer tier) |
| --- | --- | --- | --- | --- | --- |
| 3840x2160 | 8.294.400 | 4 | 10 | 3 | 20 (teto) |
| 4096x2160 | 8.847.360 | 4 | 9 | 3 | 18 |
| 8192x8192 | 67.108.864 | 0 | 1 | 0 | 2 |

Ou seja: o numero de camadas aumenta porque o orcamento de pixels cresceu, nao porque a logica de `maxLayers()` mudou. Em 8192x8192 o mod chega a 2 camadas, melhor que o original, mas longe de "muitas". Essa leitura so vale se o dispositivo cair no tier de RAM alta; nos outros tiers o ganho e menor ou nulo em certos tamanhos.

### NAO VERIFICADO

Espaco em disco, limites nativos e DEX. Nao ha prova de comportamento em runtime.

## 5. Feature 3: zoom maior

**Confianca: ALTA na constante. Interpretacao rotulada como tal.**

### OBSERVADO

Em `TTEditorView::#static_init`:

```
findproperty MAX_ZOOM; pushbyte 4;  initproperty MAX_ZOOM
findproperty MAX_ZOOM; pushbyte 96; initproperty MAX_ZOOM
```

`MIN_ZOOM` (double `0.1`) esta inalterado. O corpo do clamp em `updatePanZoom` nao mudou. `zoomFactor` getter, `TTApplication::setupUIScaling` e `TTEditorView::sizeTo` sao byte-identicos.

Referencia: `/home/erick/Documentos/projetos/at64/psccrevived/build/ps-touch-1.7.7-arm64/as3-export/scripts/com/adobe/ttpixel/editor/app/TTEditorView.as:28-30,1077-1086`.

### INFERIDO

Ampliacao maxima de 4x para 96x (incluindo 1:1, que ja era possivel). Nao afirmo que "96 = zoom ate pixels/1:1": em `TTEditorView.as:424` o `iZoomFactor` inicial e `min(1, view/model)`; `updatePanZoom` (:537, :550-551) aplica esse fator diretamente; o indicador mostra `floor(iZoomFactor*100)%` (:904). Logo `iZoomFactor=1` e 100% e 1:1, e o teto antigo de 4 (400%) ja permitia isso. O mod sobe o teto absoluto (:1077-1079, :1390) para 96x, ou 9600%.

### NAO VERIFICADO

Se 96x atinge exatamente 1:1 em todos os tamanhos depende do pipeline de render e de `setModelScale`. Validacao em dispositivo e necessaria. O patch do projeto (`dispatchEvent` de `RESIZE` em `TTPixel::iinit`) NAO esta presente no mod: o construtor e identico ao original.

## 6. DEX e nativos (fora das features)

### OBSERVADO

- `classes.dex`: 876.164 -> 4.454.248 bytes. Classes de 675 -> 3304. `method_ids_size` do cabecalho de 6534 -> 33760. Essa ultima metrica e de IDs de metodo do cabecalho, nao de metodos definidos via `class_data`.
- `classes2.dex` (9640 bytes) contem apenas `bin/mt/file/content/MTDataFilesProvider` e `MTDataFilesWakeUpActivity`, com 197 strings de `DocumentsProvider` (`openDocument`, `chmod`, `symlink`, `mt:*`). Nao ha sobreposicao com `classes.dex`.
- No SWF, cerca de 280 method bodies foram alterados (274-282 dependendo da chave de comparacao).
- `libCore.so`: 18,6 -> 24,9 MB. SONAME mudou de `libruntimeInstalled.so` para `libCore.so`.
- Tres ANEs perderam os simbolos `Java_` e ganharam secoes `.turn`/`.main`/`.maria`/`.ced` e a string `http://156.236.107.21:10001/adlog`.
- `libsome-helper.so` so exporta `Java_com_example_test_setEnv`, que chama `setenv`.
- `libc++.so` e um arquivo texto de 56 bytes: `INPUT(-landroid_support -lunwind -latomic -lc++_shared)`.
- `libc++_shared.so` nao aparece em `DT_NEEDED` nem em chamadas de `loadLibrary` na varredura de strings feita. Nao fiz varredura completa de `DT_NEEDED`.

### Busca negativa (declarada como tal)

Procurei por `MAX_LAYERS`/`maxLayers`, `downscale`/`downsampl`, `inSampleSize`, `4k`, `zoom`/`pinch`/`1:1` em DEX e `.so`. `inSampleSize` e `kSampleSize` aparecem uma vez em cada artefato, sem `const-string`. `MAX_DIMENSION`/`mMaxDimension` aparecem so no mod e vem das support libraries. Os matches de "gallery" no mod sao de regex de TLD. Os matches de zoom novo sao `TYPE_ZOOM_IN`/`TYPE_ZOOM_OUT` e `setSupportZoom`, do leanback.

Veredito: nenhum indice positivo das tres features nessa camada. Confianca alta para ausencia de indicios nos artefatos inspecionados, media para "nenhuma implementacao", porque as ANEs ofuscadas nao foram descompiladas e o bytecode de todos os metodos compartilhados nao foi comparado.

## 7. Hipoteses nao comprovadas e o que exigiria runtime

- A recompilacao de AS3 decompilado e inferida pelos artefatos de debug, mas a ferramenta e o processo exatos nao foram identificados.
- A capacidade real de criar, editar e salvar em 8192x8192 depende da decodificacao de imagem e da memoria disponivel. Nada disso foi executado.
- O ganho de camadas em 4K depende do tier de RAM detectado. O codigo mostra os tres tiers, mas nao sei qual tier um dispositivo especifico vai escolher.
- O teto de 96x pode nao ser alcancavel em todos os tamanhos por causa do pipeline de render e de `setModelScale`.
- A presenca de `libsome-helper.so`, de `setenv` e da string de `adlog` nas ANE sugere comportamento de telemetria, mas nao rastreei quem chama esses simbolos nem quando.
- O `targetSdk` 25 e a `PermissionActivity` pueden alterar o fluxo de permissoes em Android moderno. Nao testei instalacao nem fluxo de UI.
- A compatibilidade do APK com o AT64 nao foi avaliada em execucao.

O que exigiria runtime: instalacao em dispositivo, logging de `ramKilobytes`, criacao de documento acima do limite original, contagem de camadas em 4K e em 8192x8192, leitura do indicador de zoom em 1:1 e em 96x, e observacao de trafego de rede e de chamadas a `setenv`.

## 8. Recomendacoes

- Nao incorporar essas constantes ao bundle AT64 sem validacao em dispositivo. O custo de memoria em 8192 px e alto e a estabilidade e desconhecida.
- Tratar o mod como nao confiavel: certificado de terceiro, ANEs ofuscadas com string de `adlog`, `setenv` e componentes extras de provedor de arquivos.
- Validar em runtime: (i) imagem maior que o limite original, (ii) 5 ou mais camadas em 4K no tier de RAM alta, (iii) zoom ate 1:1 e ate 96x.
- Decidir se vale reproduzir apenas as constantes no AT64 em vez de adotar o APK. Reproduzir as constantes evita os componentes extras e a cadeia de assinatura de terceiro, mas exige os mesmos testes de estabilidade.
- Corrigir os rotulos de `cMegaPixelNames` se as constantes forem adotadas. O mod nao corrigiu e deixou a UI inconsistente.
- Nao confundir o ganho de camadas com uma mudanca em `maxLayers()`: se o objetivo e mais camadas, a alavanca e o orcamento de pixels, com o risco de memoria que isso implica.
-Documentar a decisao final em `docs/STATUS.md`, sem substituir o conteudo atual.

## 9. Apendice

### Hashes de referencia

| Artefato | SHA-256 |
| --- | --- |
| SWF original 1.7.7 | `d2c0e29f9229065da709f9955802c0358ec5ed59034d496c5e0c20505c458c46` |
| SWF 1.7.7 apos patch AT64 | `fd852be255683529c076dfaa77c46d4fd090fef3777129bb792f7cc1b41d7664` (confirmado) |
| SWF 1.7.7 sem resize | `f3aab8c6b3ddc34814824c6460f7fad7fda7b5da78cfd03d7fad30b6691d7447` |
| SWF 1.3.7 apos patch | `7af9b0b195c20c1aa3b9790f3d203dfa0af2fb39acc4164207ab8fb7af7ed830` (NAO verificavel localmente: nenhum SWF com esse hash existe nos repos) |
| SWF do mod | `6f58ab5eacc128cf048c0ce603ebdec0727787545fe094abb2267dbf05cebc8` |

O hash do mod nao casa com nenhum dos dois SWFs de referencia do AT64.

### Documentacao preexistente

Nao encontrei citacao textual ao mod em README, docs, git log ou codigo dos dois repos. Verifiquei `git log --grep=coolapk`, `git log -S'coolapk'` e `grep -ri`. O unico vestigio e o proprio arquivo `.apk`, ignorado pelo git.

O AT64 nao altera `TTModel.maxLayers`, `PIXEL_LIMIT_PER_AXIS`, `getMaxPixelCount`, `TTEditorView` nem `TTLayerManager`. Seu unico mecanismo relacionado e `patchInitialResizeDispatch`, que injeta `Event.RESIZE` e recalcula `zoomFactor` indiretamente via `TTApplication.resizeHandler`.

### Comandos e ferramentas usados

- enumeratei e comparei entradas ZIP por nome, tamanho e SHA-256
- `unzip` para extracao
- leitura de `AndroidManifest.xml` e do bloco de assinatura APK
- `keytool` e `apksigner` para certificado e esquema de assinatura
- leitura e comparacao de bytecode ABC via exportacao AS3 de referencia
- leitura de cabecalho DEX e contagem de classes/IDs
- varredura de strings e simbolos em ELF
- `git log`, `git grep` e `grep -ri` nos dois repositorios

### Limitacoes

- Analise estatica. Nenhum APK foi executado e nenhum dispositivo foi usado.
- ANEs ofuscadas nao foram descompiladas.
- Nem todo o bytecode de metodos compartilhados foi comparado.
- Busca negativa em DEX/`.so` nao prova ausencia de implementacao.
- O hash do SWF 1.3.7 citado nao pode ser verificado localmente.
- Os XML de layout compilados nao foram comparados em conteudo, apenas por tamanho e hash.
- Nao foi feita varredura completa de `DT_NEEDED` nos binarios.
- Os calculos de camadas assumem que `getMaxPixelCount()` e chamado com os tiers de RAM descritos no codigo de referencia.
