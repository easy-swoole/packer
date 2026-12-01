# PHP packer

PHP packer 是一个从源码构建的 PHP CLI 应用打包工具：选定 PHP 版本和扩展，把运行时与业务代码打包成**单个可执行文件**。交付后目标机无需安装 PHP、扩展或 Docker，直接 `./myapp` 即可运行。

- **一次编译，多项目复用**：`make` 编译并缓存 PHP 运行时；修改业务代码时只需重新运行 `./packer`，无需重编 PHP。
- **支持本机与跨平台静态构建**：Apple Silicon macOS、Linux `x86_64` / `aarch64` 同架构直接使用本机工具链；跨平台/跨架构生成 Linux 静态 ELF 自动通过 Docker 完成。
- **灵活控制交付与源码保护**：支持单脚本或 `packer.json` 清单，可内嵌或外置 `vendor/`、配置和日志；支持按目录预编译加密 PHP 代码（OPcache + AES-256-GCM），同时为注解扫描器保留可读声明。

> **目录**
> 1. [快速开始（3 步跑通）](#1-快速开始3-步跑通)
> 2. [环境依赖与跨平台目标](#2-环境依赖与跨平台目标)
> 3. [配置 PHP 运行时（runtime.json）](#3-配置-php-运行时runtimejson)
> 4. [打包多文件项目（packer.json）](#4-打包多文件项目packerjson)
> 5. [常见部署示例（Composer / Swoole / EasySwoole）](#5-常见部署示例composer--swoole--easyswoole)
> 6. [源码保护与随机化 Opcode](#6-源码保护与随机化-opcode)
> 7. [运行测试](#7-运行测试)
> 8. [实现原理与安全边界](#8-实现原理与安全边界)

---

## 1. 快速开始（3 步跑通）

以下命令均在本工具根目录执行。工具分两步工作：**先用 `make` 编译一次 PHP 运行时，再用 `./packer` 打包业务脚本**。

### 第 1 步：准备 PHP 源码

从 [PHP 官方发行页](https://www.php.net/releases/) 下载源码包（默认推荐 PHP `8.4.28`），解压到 `sources/` 目录并确认入口文件存在：

```sh
ls sources/php-8.4.28/sapi/cli/php_cli.c
```

### 第 2 步：生成配置并编译本机运行时

```sh
make init     # 生成默认 runtime.json
make          # 编译并缓存本机 PHP 运行时（首次耗时几分钟）
```

看到 `Built runtime for <目标>` 表示运行时已就绪。

### 第 3 步：打包并运行第一个脚本

```sh
mkdir -p dist
echo '<?php echo "Hello from PHP " . PHP_VERSION . PHP_EOL;' > dist/hello.php
./packer dist/hello.php -o dist/hello
./dist/hello
```

`-o PATH` 在输出目录内创建临时文件，链接和校验成功后才原子替换目标，并设置执行权限。发布脚本可以直接重用同一个文件名，打包失败时旧版本仍可执行。输出目录需事先创建，路径无效时会在扫描项目之前报错。

也支持 `./packer index.php > app && chmod +x app`。使用这种写法时，shell 会在打包开始前截断已有的 `app`。

> 提示：可将 `PACKER="$PWD/packer"` 写入环境变量，方便后续切到任意业务项目目录执行 `"$PACKER"`。

---

## 2. 环境依赖与跨平台目标

### 构建机依赖

构建机均需 **Python 3.9+** 和 **make**。同平台同架构构建直接走本机工具链，无需 Docker；仅在跨平台或跨架构生成 Linux 包时需要 Docker。

| 构建场景 | 所需工具与依赖 |
| --- | --- |
| Apple Silicon macOS 本机 | Xcode Command Line Tools、`autoconf`、`pkg-config`；启用源码保护需 OpenSSL，启用 GD 需 `libpng` 和 `zlib`（均需能被本机编译器与 `pkg-config` 找到）。 |
| Linux 本机（`x86_64` / `aarch64` 同架构） | C/C++ 编译与静态链接工具（`cc`、`g++`）、`binutils`（含 `readelf`）、`pkg-config`、`autoconf`、`bison`、`re2c`，以及对应静态库；打保护包还需静态 `libcrypto` 和带 OpenSSL 扩展的宿主 PHP CLI。 |
| 跨平台 / 跨架构生成 Linux 包 | 启动支持目标架构的 Docker（Mac 可用 Docker Desktop）。Linux 工具链与静态库由 [runtime/Dockerfile](runtime/Dockerfile) 提供；新增扩展依赖系统库时修改该文件后重新 `make`。首次构建镜像需要联网。 |

### 目标平台命令速查

部署到其他机器前，先在目标机执行 `uname -m` 确认架构，再按下表选择命令：

| 构建机 → 部署目标 | 构建运行时 | 打包应用 | 执行方式 |
| --- | --- | --- | --- |
| Apple Silicon Mac → Apple Silicon Mac | `make` | `./packer packer.json -o app` | 本机 |
| Linux `x86_64` → Linux `x86_64` | `make` | `./packer packer.json -o app` | 本机 |
| Linux `aarch64` → Linux `aarch64` | `make` | `./packer packer.json -o app` | 本机 |
| Mac / Linux `aarch64` → Linux `x86_64` | `make TARGET=linux/amd64` | `./packer --target=linux/amd64 packer.json -o app` | Docker |
| Mac / Linux `x86_64` → Linux `aarch64` | `make TARGET=linux/arm64` | `./packer --target=linux/arm64 packer.json -o app` | Docker |

- **运行时缓存**：本机缓存位于 `.build/<平台-架构>/`，Docker 缓存位于对应架构的 Docker 卷。每个目标默认使用最近一次成功 `make` 的构建。
- **常用构建变量**：
  - `JOBS=4 make` 设置运行时构建的并行度。`JOBS=2 ./packer packer.json -o app` 单独设置这次打包时的 opcode 预编译并行度，两个命令各自读取环境变量。
  - `make init CONFIG=runtime.dev.json` / `make CONFIG=runtime.dev.json`：使用多份运行时配置。
  - `make OPCODE=0`：不构建 PHP 8.4.28 opcode 编译器（用于其他 PHP 版本或无需预编译保护的场景）。
  - 本机构建和打包可用 `PKG_CONFIG` 指定本机的依赖查询命令。
  - Docker 构建和打包默认在容器内执行 `pkg-config --static`。此前通过 `PKG_CONFIG` 自定义容器命令的脚本，请改用 `PACKER_DOCKER_PKG_CONFIG`，在 `make` 和后续 `./packer` 中使用相同的值。命令需在镜像内可执行；Mac 上的 Homebrew 路径仅供本机构建使用。

### 多套构建环境的目录约定

同一个 packer 工具目录中，`darwin/arm64` 和 `linux/amd64` 等不同目标各自选择运行时，可以共用工具目录。对同一目标顺序切换配置时，先用 `make CONFIG=...` 选定运行时，完成这次打包后再切换到下一套配置。

**同一目标需要并行使用多套配置时，由调用方分开工具目录。** 例如，同时发布 `linux/amd64` 的 Swoole 服务和普通 CLI，可分别使用 `packer-swoole/` 和 `packer-cli/` 两份工具目录，在各自目录执行 `make` 并调用各自的 `./packer`。本机缓存随工具目录隔离，Docker 缓存卷也按工具目录路径和目标架构区分。仅分开业务项目目录时，如果调用的是同一个 `packer`，仍会共用该目标最近一次成功构建的运行时。

### 清理已编译的运行时

在工具目录执行 `make clean`，会清除**所选目标的全部运行时版本**，包括不同扩展配置、opcode seed 和未完成的构建。默认选择本机平台，也可以显式指定目标：

```sh
make cleanAll                    # 当前项目所有平台的运行时缓存
make clean                       # 当前构建机的平台和架构
make clean TARGET=linux/amd64     # Linux x86_64
make clean TARGET=linux/arm64     # Linux aarch64
make clean TARGET=darwin/arm64    # 在 Apple Silicon Mac 上清理 macOS 运行时
```

同架构本机清理对应的 `.build/<平台-架构>/` 中的运行时；跨平台或跨架构清理当前工具目录对应的 Docker 缓存卷，需要 Docker 在线。Docker 卷被容器占用时，等该目标的构建或打包结束后重试。源码、配置、已打包的程序及 Docker 工具链镜像均可继续使用。下次为该目标打包前，先执行对应的 `make` 或 `make TARGET=平台/架构`。

`make cleanAll` 先清理当前工具目录下三个目标的本地运行时，再清理当前 Docker 环境中属于该工具目录的两个 Linux 缓存卷。未安装 Docker CLI 时，命令完成本地清理并提示已跳过 Docker。若 Docker 已安装但服务不可用，或缓存卷仍被占用，命令返回错误；恢复服务或释放卷后可重复执行。

---

## 3. 配置 PHP 运行时（`runtime.json`）

工具目录布局如下：

```text
packer/
├── Makefile
├── build-runtime                # make 调用的运行时构建器
├── packer                       # 应用打包命令
├── runtime.json                 # make init 生成的运行时配置
├── sources/
│   ├── php-8.4.28/              # PHP 源码（自带扩展在 ext/ 下）
│   └── swoole-6.3.0/            # 可选：外部扩展源码（根目录含 config.m4）
├── runtime/                     # 启动器、链接脚本、Dockerfile 与保护模块
├── examples/swoole/server.php   # Swoole 服务示例
└── tests/                       # 单元与集成测试
```

`runtime.json` 和 `packer.json` 中每个 JSON 对象的键名必须唯一，重复定义会报出配置文件和键名。例如，多条保护规则应写在同一个 `protect` 对象中。

`runtime.json` 中的路径均相对于该配置文件所在目录，也支持绝对路径。构建器默认从 `--disable-all` 起步，所需扩展按需启用；修改配置后为目标平台重新执行 `make` 即可。

### 最小配置（`make init` 默认值）

```json
{
  "php": "sources/php-8.4.28",
  "configure": [],
  "extensions": {}
}
```

### 启用 PHP 自带扩展（以 GD 为例）

GD 已包含在 `sources/php-8.4.28/ext/gd/` 中，准备好 `libpng` 和 `zlib` 后直接在顶层 `configure` 启用：

```json
{
  "php": "sources/php-8.4.28",
  "configure": ["--enable-gd"],
  "extensions": {}
}
```

### 启用外部源码扩展（以 Swoole 为例）

从 [Swoole 官方发行页](https://github.com/swoole/swoole-src/releases) 下载源码解压到 `sources/swoole-6.3.0/`，确认 `ls sources/swoole-6.3.0/config.m4` 存在，然后在 `runtime.json` 登记：

```json
{
  "php": "sources/php-8.4.28",
  "configure": ["--enable-swoole"],
  "extensions": {
    "swoole": {
      "source": "sources/swoole-6.3.0",
      "configure": ["--disable-brotli"]
    }
  }
}
```

如需同时启用 GD 和 Swoole，把顶层 `configure` 改为 `["--enable-swoole", "--enable-gd"]` 即可。

---

## 4. 打包多文件项目（`packer.json`）

单脚本模式只收录一个文件。多文件项目请在**业务应用根目录**创建 `packer.json`：

```sh
cd /path/to/my-project
"$PACKER" init      # 生成最小 packer.json
mkdir -p dist
"$PACKER" packer.json -o dist/myapp
./dist/myapp server start
```

命令行参数会原样传给入口脚本（`$argv[1]` 为 `server`，`$argv[2]` 为 `start`）。同一项目可维护多份清单（如 `packer.release.json`）。

### 字段参考

`packer.json` 是 UTF-8 JSON 对象，仅支持以下 5 个顶层字段，所有路径均相对于**清单所在目录**：

| 字段 | 类型 | 必填 / 默认值 | 说明 |
| --- | --- | --- | --- |
| `entry` | 字符串 | 必填 | 启动入口脚本（支持无后缀脚本如 `bin/console`），必须落在最终收录结果内。 |
| `include` | 字符串数组 | 必填 | 要收录的文件或目录；目录递归收录（含隐藏文件），`"."` 表示整个项目目录。 |
| `exclude` | 字符串数组 | `[]` | 要排除的文件或目录，优先于 `include`；允许预先列出尚不存在的目录（如 `dist`）。 |
| `protect` | 对象 | `{}` | 键为已收录的文件或目录相对路径，值为 `PRIVATE` 或 `DECLARATIONS`。非空时默认启用 opcode 预编译。 |
| `root_constants` | 对象 | `{}` | 入口执行前定义的全局 PHP 常量，值为 `BUNDLE`（`app://bundle`）或 `BINARY_DIR`（`dirname(PHP_BINARY)`）。 |

### 路径与打包规则

- **字面匹配与大小写一致**：路径使用 `/` 分隔，不展开 `*` / `**`；每一级目录与文件名的大小写必须与磁盘完全一致（macOS 打包时也会检查）。
- **禁止越界与符号链接**：不接受绝对路径、`..` 和收录范围内的符号链接。
- **避免收录输出文件**：输出文件必须放在收录范围外（若 `"include": ["."]`，请显式在 `exclude` 中排除 `dist`、`.git`、`.env` 和清单本身；打包器不读取 `.gitignore`）。
- **包内与包外路径**：
  - 包内根目录是只读的 `app://bundle`，包内文件的 `__FILE__` / `__DIR__` 自动带该前缀，`realpath()` 对缺失文件返回 `false`。
  - 需要写入日志、PID、缓存或读取外置配置时，使用 `dirname(PHP_BINARY)`（或通过 `root_constants` 定义为 `BINARY_DIR`）。

---

## 5. 常见部署示例（Composer / Swoole / EasySwoole）

### 示例 A：全量内嵌 Composer 项目

在应用目录先执行 `composer install` 准备好 `vendor/`，配置 `packer.json`：

```json
{
  "entry": "bin/console",
  "include": ["bin/console", "src", "vendor"],
  "exclude": ["src/local.php"]
}
```

```sh
mkdir -p dist
"$PACKER" packer.json -o dist/myapp
./dist/myapp
```

### 示例 B：包内业务代码 + 外置 `vendor/` 与日志

将业务代码打包、把依赖和可写目录放在可执行文件旁边（如 `dist/vendor/`、`dist/log/`）：

```json
{
  "entry": "index.php",
  "include": ["index.php", "App"],
  "exclude": ["App/Tests"],
  "root_constants": {
    "APP_ROOT": "BUNDLE",
    "RUNNING_ROOT": "BINARY_DIR"
  }
}
```

入口脚本可将外置 Composer 自动加载指向包内命名空间，日志写入磁盘目录：

```php
$loader = require RUNNING_ROOT . '/vendor/autoload.php';
$loader->setPsr4('App\\', APP_ROOT . '/App');
file_put_contents(RUNNING_ROOT . '/log/app.log', "started\n", FILE_APPEND);
```

**EasySwoole 3.x-dev 双根目录约定**：将 `root_constants` 设为 `"EASYSWOOLE_ROOT": "BUNDLE"` 与 `"RUNNING_ROOT": "BINARY_DIR"`，部署时把 `vendor/`、`EasySwooleEvent.php` 和 `dev.php` / `produce.php` 放在二进制同级目录即可。

### 示例 C：打包并跨平台发布 Swoole HTTP 服务

先按 [启用外部源码扩展](#启用外部源码扩展以-swoole-为例) 配置 `runtime.json`。

```sh
# 本机构建并运行
make
mkdir -p dist
./packer examples/swoole/server.php -o dist/server
./dist/server server start 9501
# 另一终端验证：curl http://127.0.0.1:9501/
```

从 Mac 跨平台发布到 Linux `x86_64`（需启动 Docker）：

```sh
make TARGET=linux/amd64
./packer --target=linux/amd64 examples/swoole/server.php -o dist/server-linux-amd64
file dist/server-linux-amd64
```

将 `dist/server-linux-amd64` 复制到服务器即可直接 `./server-linux-amd64 server start 9501` 运行，无需 Docker 或 PHP 环境。Linux 产物为静态 ELF（打包器会自动校验架构与动态依赖）；macOS 产物链接系统库，可用 `otool -L` 查看。

---

## 6. 源码保护与随机化 Opcode

### 快速体验

仓库自带完整示例 [tests/protection/packer.json](tests/protection/packer.json)。打包机需带 OpenSSL 扩展的 PHP CLI；若使用 `DECLARATIONS` 模式，先安装声明解析器：

```sh
composer install -d runtime/protection --no-dev
make
mkdir -p dist
./packer tests/protection/packer.json -o dist/protection-probe
./dist/protection-probe
# 预期输出：protection OK
```

示例清单如下：

```json
{
  "entry": "entry.php",
  "include": ["entry.php", "App", "inspect.php"],
  "protect": {
    "App": "PRIVATE",
    "App/Controllers": "DECLARATIONS"
  }
}
```

### 保护模式对比

| 模式 | `require` / 执行 | `file_get_contents()` 读取 | 适用场景 |
| --- | --- | --- | --- |
| `PRIVATE` | 正常执行原实现 | 返回 `false`（目录扫描仍可见文件名） | 内部业务、服务层、仅需反射读取元数据的类 |
| `DECLARATIONS` | 正常执行原实现 | 返回保留签名、PHPDoc、Attributes、常量与属性默认值的声明文本（已移除方法体） | 依赖文件流扫描注解的控制器或模型 |
| 未配置保护 | 正常执行 | 读取原文件（原始字节存于二进制只读段） | 入口文件、静态资源、非敏感依赖 |

- **匹配优先级**：文件规则优先于目录规则，多层目录取最接近文件的一层。
- **文件筛选**：目录规则匹配 `.php`、`.inc`、`.phtml`（忽略大小写）以及含 `<?php` / `<?=` 的无后缀脚本；`.md`、`.js` 等非 PHP 资源原样保留；其他后缀的可执行模板可按具体文件路径单独配置。

### Opcode 预编译与 `--no-opcode`

- 命中保护规则时需要宿主 PHP CLI 提供 OpenSSL 和可用的 `openssl_encrypt()`。默认 opcode 模式在启动目标编译器前检查该依赖；普通打包可直接使用已构建的运行时。
- 清单包含非空 `protect` 规则时，`./packer` 默认使用目标运行时配套的 `opcode-php` 预编译受保护文件，经 AES-256-GCM 加密后嵌入二进制，运行期直接恢复到 OPcache 共享内存执行。
- 加密器逐个处理文件，直接写入二进制密文；声明视图单独写入临时目录供打包使用。打包时的加密内存主要取决于最大的单个文件，文件索引随文件数增长。
- 传入 `--no-opcode` 可回退为**源码加密模式**（仍支持 `PRIVATE` / `DECLARATIONS`），适用于非 PHP 8.4.28 运行时（配合 `make OPCODE=0`）。
- 打包器会自动根据保护文件数量与镜像体积估算 OPcache 配额（最低 10,000 个键、128 MiB 共享内存）；若共享内存耗尽或待重启，首次加载新受保护脚本会明确报错，避免常驻进程反复分配私有内存。
- 发布产物默认禁用 `dl()`、锁死 `opcache.file_cache` 仅限打包期使用、拆分存放 AES 密钥并在初始化解密上下文后清零临时密钥；macOS 产物自动 `strip -x` 并 ad-hoc 签名，Linux 产物静态链接时剥离符号。

### 随机化 Opcode 映射表（可选）

普通 `make` 使用标准 PHP 8.4.28 opcode 编号。如需为发行版生成独立的 Zend VM 指令编号映射（目前仅支持 PHP 8.4.28），可使用 `make random-opcode`：

```sh
# 自动生成随机种子构建（终端会输出本次使用的 Opcode seed）
make random-opcode

# 使用同一 seed 在本机和 Linux 目标复现相同映射
make random-opcode OPCODE_SEED=release-a
make random-opcode TARGET=linux/amd64 OPCODE_SEED=release-a
```

- 纯 Python 在 `work` 副本中重排 `Zend/zend_vm_opcodes.h`、`Zend/zend_vm_opcodes.c` 与 `Zend/zend_vm_execute.h` 的分发表（无需 PHP 解释器、不修改 `sources/` 原源码），同时保留 `ZEND_NOP = 0` 及引擎依赖的连续指令族偏移。
- 映射表的 SHA-256 摘要会写入 `zend_system_id`，加载器会在执行前拒绝使用不同映射编译的 OPcache 镜像。
- `OPCODE_SEED` 计入缓存指纹，标准构建与不同 seed 的随机构建各自独立缓存。发行产物保留 opcode 名称表以维持 Zend 诊断工具可用，映射仍可从二进制读取。

### 大项目的启动与打包性能

打包器把目录列表和文件索引追加到只读资源段尾部。新进程启动时通过一次 `resource_read()` 和一次 JSON 解码建立索引。应用内容、声明视图仍使用各自的字节偏移，`PRIVATE` 文件仅在公开索引中记录长度。

在 Apple M2（8 核、16 GiB）、macOS arm64、PHP 8.4.28 上，用相同入口和运行时分别生成两种索引布局的可执行文件。每种先预热一次，再交替启动 31 次新进程。下表是启动到退出的耗时中位数和进程峰值 RSS 中位数，系统文件缓存已预热。

| 包内文件数 | 启动耗时，旧布局 → 新布局 | 峰值 RSS，旧布局 → 新布局 |
| --- | --- | --- |
| 1 | 11.9 → 11.7 ms | 11.4 → 11.4 MiB |
| 5,000 | 17.4 → 13.5 ms | 19.1 → 13.6 MiB |

保护文件按每批最多 128 个预编译。默认同时启动的编译器数量取 CPU 数、4 和批次数的最小值。单批直接串行执行。每批独立使用 OPcache 文件缓存，生成的镜像按清单的固定顺序对应源文件。在内存紧张的构建机上可以运行 `JOBS=1 ./packer packer.json -o app` 改为串行；`JOBS` 接受正整数，本机和 Docker 打包均生效。

下表使用相同的 1,024 个受保护 PHP 类，每个类有 16 个方法，共 8 批。1 路为原串行实现，2、4 路为批次并发。每种设置轮换顺序运行 3 次，计时范围为预编译阶段（含队列、编译和镜像搬运）。每格依次列出耗时中位数和编译器进程 RSS 合计的采样峰值中位数。RSS 相加可能重复计算共享内存页。

| 构建环境 | 1 路 | 2 路 | 4 路 |
| --- | --- | --- | --- |
| M2 本机，`darwin/arm64` | 6.90 s / 11.8 MiB | 3.53 s / 23.4 MiB | 1.98 s / 46.8 MiB |
| M2 上的 Docker Desktop，`linux/amd64` 仿真 | 1.78 s / 15.9 MiB | 1.43 s / 31.8 MiB | 1.215 s / 63.7 MiB |

本机运行时启用了 Swoole，容器使用基础 PHP 运行时，Docker 分配了 8 核。每行内使用同一运行时比较并发度。实际收益取决于文件数量、代码复杂度和构建机资源。

---

## 7. 运行测试

在工具根目录执行 `make test-light` 可运行轻量回归。需要 Python 3.9+、make 和带 OpenSSL 的 PHP CLI（8.1+）。这组测试覆盖清单路径、输出校验、载荷格式、预编译批次和目标选择，可直接在全新检出上执行。GitHub Actions 在每次 push 和 pull request 时运行同一命令。

完整集成测试会实际链接和运行应用。准备好本机运行时并安装 `runtime/protection` 依赖后，可在工具根目录执行：

```sh
# 1. 统一运行路径、载荷、链接配置、发布加密与端到端测试
python3 -m unittest discover -s tests

# 2. 单独运行 opcode 端到端测试（可指定 --target=linux/amd64 和 --pressure 缓存压力测试）
python3 tests/test_opcode.py --pressure

# 3. 验证两套随机 Opcode 运行时的隔离性与名称查表往返（macOS 示例）
make random-opcode OPCODE_SEED=test-a
first_runtime=$(cat .build/darwin-arm64/runtime.ready)
make random-opcode OPCODE_SEED=test-b
PACKER_TEST_OTHER_VM=".build/darwin-arm64/$first_runtime" python3 -m unittest discover -s tests -p test_opcode_map.py

# 4. Swoole 多进程与 SIGUSR1 reload 回归（需先启用 Swoole 并 make）
python3 tests/test_swoole.py --target=darwin/arm64
# 或并入统一测试：PACKER_TEST_SWOOLE=darwin/arm64 python3 -m unittest discover -s tests
```

---

## 8. 实现原理与安全边界

| 阶段 | 使用的技术 | 核心机制 |
| --- | --- | --- |
| 构建运行时 | Make、Python 3、php-src、Autoconf、C/C++ 工具链 | `build-runtime` 复制 PHP 与外部扩展源码到缓存目录，按需注入补丁并编译可复用的 CLI 目标文件。 |
| 打包应用 | Python 3、汇编 `.incbin`、原生链接器 | `packer` 收录文件并写入只读数据段，与 C 启动器和缓存运行时链接为 Mach-O 或静态 ELF。 |
| 执行入口 | C 启动器、PHP CLI、PHP stream wrapper | 注册只读 `app://bundle/` 流包装器，设置参数后 `require` 入口脚本，包内文件纯内存读取。 |
| 源码保护 | OPcache、OpenSSL AES-256-GCM、nikic/php-parser | 打包期分批调用目标 `opcode-php` 预编译并加密；运行期按需认证解密并恢复到 OPcache SHM。 |

**安全边界与二次开发**：
- 工具直接使用 `php-src` 的 CLI，不依赖 `phpmicro`。
- 每次打包使用独立 AES-256-GCM 密钥与文件级 nonce，认证数据绑定包内路径、保护模式和载荷类型。但密钥与解密逻辑随二进制分发，拥有二进制和进程控制权的人仍可分析或逆向程序。
- 若商业交付需要进一步提高逆向成本，可在私有分支中对受保护方法做 opcode 指令插花、隐藏名称表或新增私有 VM 指令，并在发行版中校验指令版本、充分回归业务行为与性能。
