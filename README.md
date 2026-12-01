# PHP packer

PHP packer 是一个从源码构建的 PHP CLI 应用打包工具。你选定 PHP 版本和扩展，把它们和应用入口一起发布成一个可执行文件。比如交付一个 Swoole 服务后，使用者执行 `./server server start 9501` 就能启动服务，目标机无需另装 PHP 或 Swoole。



## 它解决什么问题

- **固定部署环境。** PHP 版本、扩展和编译选项在构建时确定。在 Apple Silicon Mac 上开发时，可以用同一份业务代码分别生成 macOS 开发版和适用于 CentOS Stream 的 Linux 静态可执行文件。
- **让多个应用复用一次编译。** 同一目标平台上的项目可以共用一套 PHP 运行时。修改业务代码只需重新打包，变更 PHP 或扩展才需要重新构建运行时。
- **控制交付内容。** 可以把业务代码和 Composer 依赖一起内嵌，也可以把配置、静态资源和日志留在磁盘。需要保护源码时，可按目录加密，并为依赖注解扫描的控制器保留可读声明。

## 技术栈和实现原理

| 阶段 | 使用的技术 | 实际做了什么 |
| --- | --- | --- |
| 构建运行时 | Make、Python 3、php-src、Autoconf、C/C++ 工具链 | `make` 调用 `build-runtime`，把 PHP 和外部扩展源码复制到构建目录，运行 `buildconf`（按需）和 `configure`，编译并缓存指定平台的 PHP CLI 与扩展目标文件。 |
| 打包应用 | Python 3、汇编 `.incbin`、原生链接器 | `packer` 按脚本或清单收录文件，把启动代码和应用数据嵌入目标文件，再与 C 启动器、已有运行时链接。macOS 生成 Mach-O，Linux 同架构使用本机工具链，跨平台使用 Docker 的 Alpine/musl 工具链，两条路径都生成静态 ELF。 |
| 执行入口 | C 启动器、PHP CLI、PHP stream wrapper | 启动器调用内嵌的 PHP CLI，注册只读的 `app://bundle/`，通过 `require` 执行入口并传入命令行参数。包内 PHP 文件在内存中加载。 |
| 可选的源码保护 | OPcache、OpenSSL AES-256-GCM、nikic/php-parser | 默认用目标运行时预编译受保护的文件，加密编译结果。执行时在内存中恢复 opcode，交给 Zend VM。需要供扫描器读取的声明由 PHP 解析器在打包时生成。 |

工具直接使用 php-src 的 CLI，不依赖 phpmicro。`make` 准备的是**可供链接的运行时**，最终交付给用户的应用二进制由 `packer` 生成。

**同平台、同架构的构建和打包直接使用本机工具链，无需 Docker。** 这适用于 Apple Silicon Mac、Linux x86_64 和 Linux aarch64，包括带 `protect` 的打包。从 Mac 打 Linux 包、从 Linux 打另一种 Linux 架构的包时使用 Docker。交付后的程序可以直接在目标机运行。

普通 `make` 会同时构建该目标的 opcode 编译器（当前适配 PHP 8.4.28）。只需要传统运行时或使用其他 PHP 版本时，可以指定 `make OPCODE=0`。

## 构建打包环境

以下操作都在包含 `Makefile` 和 `packer` 的工具目录中执行。首次使用按顺序准备工具、放置源码、生成配置，再为部署目标编译运行时。

### 1. 准备构建工具和系统依赖

构建机需要 Python 3.9+ 和 make。按目标平台准备对应工具链。

| 构建目标 | 系统依赖放在哪里 |
| --- | --- |
| Apple Silicon macOS | 在 Mac 上安装 Xcode Command Line Tools、autoconf、pkg-config 和扩展需要的开发库。使用源码保护时需要 OpenSSL；启用 GD 时需要 libpng 和 zlib。头文件和库需要能被本机编译器、pkg-config 找到。 |
| Linux 本机，同架构 | 在构建机安装 C/C++ 编译及静态链接工具（默认 cc 和 g++）、binutils（含 readelf）、pkg-config、autoconf、bison 和 re2c。准备本机 libc、C++ 运行库及所选扩展所需的开发头文件和静态库；打保护包还需要静态 libcrypto 和带 OpenSSL 扩展的宿主 PHP CLI。 |
| 跨平台或跨架构生成 Linux 包 | 启动支持目标架构的 Docker，在 Mac 上可使用 Docker Desktop。Linux 编译器、开发包和静态库由 `runtime/Dockerfile` 安装在镜像里。新增扩展依赖其他系统库时，把相应开发包和静态库加到该文件，再执行目标平台的构建命令。首次准备镜像需要联网。 |

### 2. 放置 PHP 源码、扩展源码和应用依赖

下载选定版本的**源码包**，解压到工具目录的 `sources/`。PHP 和每个外部扩展各占一个子目录。默认构建只需准备 PHP 8.4.28 源码。运行后面的 Swoole 服务示例时，再准备 Swoole 6.3.0 源码。下载入口见 [PHP 官方发行页](https://www.php.net/releases/) 和 [Swoole 官方发行页](https://github.com/swoole/swoole-src/releases)。

```text
pack/
├── Makefile
├── build-runtime                # make 调用的编译工具
├── packer                       # 应用打包命令
├── sources/
│   ├── php-8.4.28/
│   │   ├── sapi/cli/php_cli.c
│   │   └── ext/gd/              # PHP 自带扩展
│   └── swoole-6.3.0/            # 可选，仅用于启用 Swoole 的构建
│       └── config.m4            # Swoole 源码根目录的标志文件
├── runtime/
│   ├── runtime.example.json     # make init 使用的模板
│   └── …                        # 启动器、链接工具、Linux 工具链和保护模块
├── runtime.json                 # make init 生成
├── examples/swoole/server.php   # 可直接打包的服务示例
└── tests/
```

**检查解压层级。** 在工具目录确认 PHP 源码入口存在。启用 Swoole 时，再检查它的 `config.m4`。如果解压出的目录名是 `swoole-src-6.3.0`，可以保留原名，然后把 `runtime.json` 的 `source` 改成实际目录。构建器会把外部扩展复制到 PHP 工作副本的 `ext/`，原始源码可以供多个目标复用。

```sh
ls sources/php-8.4.28/sapi/cli/php_cli.c
ls sources/swoole-6.3.0/config.m4    # 仅启用 Swoole 时检查
```

这几类依赖在不同阶段使用。**PHP 自带扩展**（如 GD）已在 `sources/php-8.4.28/ext/`。**外部 PHP 扩展**（如 Swoole）各自在 `sources/` 下保留独立源码目录。**Composer 包**属于业务应用，在应用根目录用 `composer install` 安装到该项目的 `vendor/`，到打包阶段再决定内嵌或外置。

### 3. 生成运行时配置

在工具目录执行以下命令。`PACKER` 保存打包工具的绝对路径，方便后面切换到应用目录使用。

```sh
PACKER="$PWD/packer"
make init                           # 首次生成 runtime.json
```

如果已有 `runtime.json`，直接编辑即可。`php` 和扩展的 `source` 路径相对于这份配置文件，也可以填写绝对路径。

#### 默认配置

`make init` 只指定 PHP 源码。Swoole 和 GD 都是可选扩展，按应用需要启用。

```json
{
  "php": "sources/php-8.4.28",
  "configure": [],
  "extensions": {}
}
```

#### 只启用 GD

GD 源码随 PHP 提供，位于 `sources/php-8.4.28/ext/gd/`。在目标工具链中准备好 libpng 和 zlib，然后在 `runtime.json` 的顶层启用 GD。

```json
{
  "php": "sources/php-8.4.28",
  "configure": ["--enable-gd"],
  "extensions": {}
}
```

#### 从本地源码启用 Swoole

把 Swoole 源码解压到 `sources/swoole-6.3.0/`，确认目录下有 `config.m4`。顶层 `configure` 启用 Swoole，`extensions.swoole.source` 指定源码目录，`extensions.swoole.configure` 填写该扩展的编译选项。下面的示例关闭 Brotli 支持。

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

如果同时需要 GD 和 Swoole，把上例的顶层 `configure` 改为 `["--enable-swoole", "--enable-gd"]` 即可。更新配置后，为目标平台重新执行 `make`。

### 4. 为目标平台编译运行时

在构建机上运行 `make` 和 `./packer` 时，两者都默认选择本机平台。要给另一台机器发布，先用 `uname -m` 确认部署机架构，再按下表选择命令。表中的 `packer.json` 可替换为应用清单的路径，打包结果写到标准输出。

| 构建机 → 部署目标 | 编译运行时 | 打包应用 | 执行环境 |
| --- | --- | --- | --- |
| Apple Silicon Mac → Apple Silicon Mac | `make` | `./packer packer.json > app` | 本机 |
| Linux x86_64 → Linux x86_64 | `make` | `./packer packer.json > app` | 本机 |
| Linux aarch64 → Linux aarch64 | `make` | `./packer packer.json > app` | 本机 |
| Mac 或 Linux aarch64 → Linux x86_64 | `make TARGET=linux/amd64` | `./packer --target=linux/amd64 packer.json > app` | Docker |
| Mac 或 Linux x86_64 → Linux aarch64 | `make TARGET=linux/arm64` | `./packer --target=linux/arm64 packer.json > app` | Docker |

显式指定与本机相同的目标也会使用本机工具链。例如，在 x86_64 CentOS Stream 上执行 `make TARGET=linux/amd64`，效果与 `make` 相同。

看到 `Built runtime for <目标>` 表示运行时已就绪。本机缓存位于工具目录的 `.build/darwin-arm64/`、`.build/linux-amd64/` 或 `.build/linux-arm64/`。通过 Docker 构建的 Linux 运行时继续保存在对应架构的 Docker 卷中。每个目标使用最近一次成功构建选中的配置。更换 PHP、扩展或编译参数后，为相应目标重新执行 `make`。只修改应用代码或保护规则时，重新运行 `packer` 即可。

需要多份配置时，用 `make init CONFIG=runtime.dev.json` 生成另一份模板，再用 `make CONFIG=runtime.dev.json TARGET=linux/amd64` 指定配置和目标。可通过 `JOBS=4 make` 设置并行编译数。使用自定义 `pkg-config` 时，在执行 `make` 和 `./packer` 的环境中设置 `PKG_CONFIG`；本机构建时该命令需要在本机可执行，使用 Docker 时需要在构建容器内可执行。

**在 Linux 构建机上打同架构的包。** 准备好 `runtime.json` 和工具链后，在工具目录执行下面的命令。项目清单包含 `protect` 时，打包器在本机运行该运行时配套的 `opcode-php`；使用 `DECLARATIONS` 时，先安装后文说明的声明解析器。

```sh
make
mkdir -p dist
./packer /path/to/project/packer.json > dist/myapp && chmod +x dist/myapp
./dist/myapp
```

如果 `./packer` 提示目标运行时缺失或过期，请在这台构建机的工具目录执行提示中的 `make TARGET=…`，再重新打包。本机与 Docker 各自维护运行时缓存。Linux 本机缺少静态库时，需要在构建机补齐对应依赖后重试。

## packer.json 应用清单

在应用根目录运行 `"$PACKER" init`，会在当前目录创建下面这份最小清单。目录中已有 `packer.json` 时，命令会提示文件已存在。准备好 `index.php` 后即可打包。

```json
{
  "entry": "index.php",
  "include": ["index.php"]
}
```

```sh
mkdir -p dist
"$PACKER" packer.json > dist/myapp && chmod +x dist/myapp
./dist/myapp server start
```

程序会执行 `index.php`，入口通过 `$argv[1]` 和 `$argv[2]` 取得 `server` 和 `start`。同一项目可以有多份清单，例如 `"$PACKER" --target=linux/amd64 packer.release.json > dist/server`。PHP 版本及扩展由 `runtime.json` 配置，目标架构由 `--target` 选择，输出文件由 shell 重定向指定。

### 字段参考

清单是 UTF-8 JSON 对象，仅接受以下五个顶层字段。所有文件路径都相对于**清单所在目录**，即使从另一个工作目录调用打包器也是如此。

| 字段 | 类型 | 必填或默认值 | 用法 |
| --- | --- | --- | --- |
| `entry` | 字符串 | 必填 | 启动时执行的单个 PHP 文件，可以是 `index.php`，也可以是无后缀的 `bin/console`。入口必须包含在最终收录结果中，可单独列出或由其父目录收录。 |
| `include` | 字符串数组 | 必填 | 列出要收录的文件和目录。目录递归收录，包含隐藏文件；`"."` 表示清单所在的整个目录。应用通过 `require` 或 Composer 加载的包内依赖也要在范围内。 |
| `exclude` | 字符串数组 | `[]` | 从收录范围排除文件或整棵目录，优先于 `include`。允许预先列出尚不存在的目录，例如 `dist`。排除父目录后，单独列入其子文件也不会收录。 |
| `protect` | 对象 | `{}` | 键是包内文件或目录的相对路径，值为 `PRIVATE` 或 `DECLARATIONS`。规则只作用于已收录内容。非空规则默认触发 opcode 预编译。 |
| `root_constants` | 对象 | `{}` | 键是应用使用的 PHP 常量名，值为 `BUNDLE` 或 `BINARY_DIR`。打包器在执行入口前定义这些常量。名称须匹配 `[A-Za-z_][A-Za-z0-9_]*`，并避开 PHP 或扩展已经定义的常量。 |

路径使用 `/` 分隔，按字面匹配，不展开 `*` 或 `**`。清单里各级目录和文件名的大小写必须与磁盘一致，macOS 打包时也会检查。绝对路径、含 `..` 的路径和收录范围内的符号链接会报错。使用 `"include": ["."]` 时，按需排除 `.git`、`.env`、清单本身和输出目录；打包器不会读取 `.gitignore`。输出应位于最终收录范围外，且不能与输入文件同名同路径，因为 shell 会在打包开始前创建或截断输出文件。

### 完整示例：包内控制器、外置依赖和日志

假设项目入口是 `index.php`，控制器在 `App/HttpController/`，测试在 `App/Tests/`。下面的清单收录业务代码，把 Composer 依赖和日志留在可执行文件旁边。

```json
{
  "entry": "index.php",
  "include": ["index.php", "App"],
  "exclude": ["App/Tests"],
  "root_constants": {
    "APP_ROOT": "BUNDLE",
    "RUNNING_ROOT": "BINARY_DIR"
  },
  "protect": {
    "App": "PRIVATE",
    "App/HttpController": "DECLARATIONS"
  }
}
```

- **执行与扫描。** 两种模式都可通过 `require` 执行。用 `file_get_contents()` 读取时，`PRIVATE` 返回 `false`，`DECLARATIONS` 返回含签名、PHPDoc 和 Attributes 的声明文本。文件规则优先于目录规则，目录之间以最接近文件的一层为准。因此扫描器能读取控制器声明，`App/Tests` 下的文件则不会进入包。
- **规则匹配。** 目录规则选中 `.php`、`.inc`、`.phtml`（后缀忽略大小写），以及含 `<?php` 或 `<?=` 标记的无后缀文件。其他后缀的 PHP 模板可按完整文件名配置。规则路径必须对应包内文件或目录，非空规则合计必须选中至少一个文件。省略 `protect` 或填 `{}` 即可普通打包。保护模式的构建依赖和 `--no-opcode` 用法见后面的源码保护示例。
- **包内外路径。** 本例中 `APP_ROOT` 为只读的 `app://bundle`。包内控制器的 `__FILE__` 和 `__DIR__` 也使用这个前缀。`RUNNING_ROOT` 为 `dirname(PHP_BINARY)`，即二进制所在的磁盘目录。访问缺失的包内文件时，`realpath()` 返回 `false`；应用要读取外置文件时应明确使用磁盘路径。

例如产物为 `dist/myapp`，部署时把 Composer 依赖放在 `dist/vendor/`，并准备可写的 `dist/log/`。若项目按普通 PSR-4 规则将 `App\` 命名空间映射到 `App/`，入口可以把外置 Composer 加载器的查找目录指向包内，同时把日志写到磁盘。

```php
$loader = require RUNNING_ROOT . '/vendor/autoload.php';
$loader->setPsr4('App\\', APP_ROOT . '/App');
file_put_contents(RUNNING_ROOT . '/log/app.log', "started\n", FILE_APPEND);
```

## 示例一：打包并部署 Swoole HTTP 服务

先按[从本地源码启用 Swoole](#从本地源码启用-swoole) 配置 `runtime.json`。在 Apple Silicon Mac 或 Linux 上，以下命令会构建并启动本机架构的服务。在与部署机同架构的 Linux 构建机上，生成的 `dist/server` 就是可交付的静态 ELF。

```sh
make
mkdir -p dist
./packer examples/swoole/server.php > dist/server && chmod +x dist/server
./dist/server server start 9501
```

服务监听本机回环地址。在另一个终端执行 `curl http://127.0.0.1:9501/`，响应会给出实际运行的 PHP 和 Swoole 版本。命令行参数会传给 PHP 入口。

如果构建机是 Mac，部署机是 x86_64 CentOS Stream，先启动 Docker，再在工具目录执行以下命令。`make` 在容器中编译并缓存 Linux 运行时，`packer` 在容器中把应用与该运行时链接成最终文件。从 Mac 打 Linux 包时，即使运行时已经缓存，每次打包仍需要 Docker。

```sh
make TARGET=linux/amd64          # 首次构建或更改运行时配置后执行
mkdir -p dist
./packer --target=linux/amd64 examples/swoole/server.php > dist/server-linux-amd64 && chmod +x dist/server-linux-amd64
file dist/server-linux-amd64
```

把 `dist/server-linux-amd64` 复制到服务器，执行 `chmod +x server-linux-amd64 && ./server-linux-amd64 server start 9501`。服务器无需安装 Docker。Linux 产物静态链接 PHP、扩展及所需库，打包器会检查 ELF 架构、动态解释器和共享库依赖。应用需要的外部配置、证书和数据仍由部署方提供。macOS 产物使用系统库，可以用 `otool -L` 查看依赖。

### 从单脚本扩展到 Composer 项目

单脚本模式只收录指定文件。对于多文件项目，在应用根目录编写上文介绍的 `packer.json`。假设入口是 `bin/console`，业务代码在 `src/`，需要内嵌 Composer 依赖，可以将清单改为如下内容。

```json
{
  "entry": "bin/console",
  "include": ["bin/console", "src", "vendor"],
  "exclude": ["src/local.php"]
}
```

先准备好项目的 `vendor/`，再从应用目录打包。如果工具提示目标运行时缺失，回到工具目录运行对应的 `make TARGET=...`。

```sh
mkdir -p dist
"$PACKER" packer.json > dist/myapp && chmod +x dist/myapp
./dist/myapp
```

#### EasySwoole 的目录约定

对支持双根目录的 EasySwoole 3.x-dev 入口，可以直接把 `easyswoole.php` 设为入口。下面的例子收录入口和 `App/`，把 Composer 依赖放在磁盘。

```json
{
  "entry": "easyswoole.php",
  "include": ["easyswoole.php", "App"],
  "root_constants": {
    "EASYSWOOLE_ROOT": "BUNDLE",
    "RUNNING_ROOT": "BINARY_DIR"
  }
}
```

部署时，把 `vendor/`、`EasySwooleEvent.php`、所选模式的 `dev.php` 或 `produce.php` 以及应用依赖的外部文件放在**可执行文件旁边**。例如产物是 `dist/myapp`，外置依赖就是 `dist/vendor/`。框架从 `EASYSWOOLE_ROOT` 加载包内应用，日志和临时文件使用 `RUNNING_ROOT` 下的可写目录。全量内嵌时，将依赖、事件文件、配置及其他只读资源加入 `include`。

## 示例二：保护订单控制器的源码，同时保留注解

仓库的 `tests/protection/` 是一个完整的小应用。`App/Controllers/Order.php` 包含订单方法及其路由注解，`App/value.php` 是只需执行的内部文件。目标是让订单方法照常运行、文档工具能读取控制器声明，同时隐藏这两个文件的实现。

**准备打包依赖。** 打包机需要带 OpenSSL 扩展的 PHP CLI，目标链接环境需要 libcrypto 头文件和静态库。此示例还会生成声明文本，在工具目录安装它使用的解析器。

```sh
composer install -d runtime/protection --no-dev
```

**设置应用清单。** 示例已提供 `tests/protection/packer.json`，内容如下。应用自己的保护规则也写在 `packer.json`，路径相对于该清单。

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

**打包并验证。** 以下命令适用于 Apple Silicon Mac、x86_64 Linux 和 aarch64 Linux。在工具目录执行 `make`，用 PHP 8.4.28 构建本机运行时及配套的 opcode 编译器。随后打包和执行受保护的示例，全程无需 Docker。

```sh
make
mkdir -p dist
./packer tests/protection/packer.json > dist/protection-probe && chmod +x dist/protection-probe
./dist/protection-probe
# 预期输出 protection OK
```

入口会执行 `Order::price()`，并检查以下读取行为。

| 读取对象 | 执行时 | 用 `file_get_contents()` 读取时 |
| --- | --- | --- |
| `App/value.php` → `PRIVATE` | `require` 执行原实现 | 返回 `false`，目录扫描仍可看到文件名 |
| `App/Controllers/Order.php` → `DECLARATIONS` | 订单方法执行原实现，类和方法可反射 | 可读到 `price(int $quantity = 2): int`、PHPDoc 和路由 Attribute，方法体已移除 |
| `entry.php` → 未配置保护 | 正常执行 | 可读取原文件。普通文件以原始字节嵌入二进制的只读段 |

**应用到自己的项目。** 如果注解工具通过反射读取已加载类的元数据，可以使用 `PRIVATE`。如果工具通过文件流扫描控制器或模型，给对应目录配置 `DECLARATIONS`。声明视图会公开签名、PHPDoc、Attributes、常量和属性默认值。依赖方法体、原始行号或动态声明的工具，需要用项目实际的扫描命令验证。

每次打包生成独立的 AES-256-GCM 密钥，各文件使用不同的 nonce。认证数据绑定包内路径、保护模式和载荷类型。二进制分开存放密钥的两部分，加载器在初始化解密上下文后清除临时密钥。获得二进制的人仍拥有还原密钥所需的信息，受保护代码的字面量和运行行为仍可分析。

### 保护文件的默认编译方式

清单有非空 `protect` 规则时，`./packer packer.json` 默认预编译命中的文件，加密结果后嵌入应用。其他文件仍按普通方式收录。省略 `protect`、使用 `"protect": {}` 或直接打包单个 PHP 脚本时，使用普通打包。`--opcode` 可显式要求预编译，此时必须有受保护的文件。预编译失败时打包会报错退出；切换为源码加密需要显式传入 `--no-opcode`。

| 情况 | 打包行为 |
| --- | --- |
| PHP 8.4.28，`darwin/arm64`、`linux/amd64` 或 `linux/arm64` | 用 `make TARGET=平台/架构` 准备运行时，再用 `./packer --target=平台/架构 packer.json > app` 打包。同一目标的编译器和链接器使用同一个运行时构建。 |
| 当前目标尚未构建，或上一次用 `OPCODE=0` 构建 | 按错误提示为目标重新执行 `make`。同架构 Linux 构建机直接运行目标编译器，跨平台或跨架构时在 Docker 中运行。 |
| 其他 PHP 版本 | 当前 opcode 加载器只适配 PHP 8.4.28。可用 `make OPCODE=0 TARGET=平台/架构` 构建，再显式使用 `./packer --no-opcode --target=平台/架构 packer.json > app` 做源码加密。 |

`--no-opcode` 仍执行 `PRIVATE` 和 `DECLARATIONS` 的保护规则，运行时会解密 PHP 文本并编译。默认的 opcode 路径则直接恢复编译结果，其中包含字面量和反射元数据。两种路径都允许分析业务逻辑。

打包器分批启动目标 PHP，每份文件在独立的 Zend 请求里编译。由于 PHP CLI 将 `--repeat` 标为内部选项，构建运行时时会验证它确实能连续执行两次独立请求。运行时按保护文件数量与编译镜像大小估算 OPcache 配额，最低保留 10,000 个键和 128 MiB 共享内存。同一请求再次 `include` 已验证且仍有效的脚本时，可以直接复用共享 opcode。包外 PHP 文件也可能占用这块缓存。如果缓存确实耗尽或正在等待重启，首次加载新的受保护脚本会明确报错，避免常驻进程反复分配私有内存。

发布的程序禁用 PHP 内置的 `dl()`。需要增加扩展时，在 `runtime.json` 中启用它，再为相应目标执行 `make`。OPcache 磁盘文件缓存仅供打包阶段的编译器使用，运行期使用共享内存；包外脚本保留时间戳校验，排障仍可使用 OPcache 状态接口。macOS 发布产物会精简符号并执行 ad-hoc 签名，Linux 产物在静态链接时剥离符号。

本版更新了运行时 ABI。请为每个发布目标重新执行一次 `make`，再用新版打包器生成程序。

准备好本机运行时与声明解析器后，运行 `python3 -m unittest discover -s tests` 可统一执行路径、载荷格式、链接工具配置和本机端到端测试。单独运行 `python3 tests/test_opcode.py`（Linux 目标加 `--target=linux/amd64` 或 `--target=linux/arm64`）可以检查加密记录中的 OPcache 格式，以及移除测试项目源码后的 Composer 类加载、相对路径、反射、声明扫描、方法执行和反复 `include` 的内存占用。加 `--pressure` 会额外运行共享缓存容量不足时的回归测试。

### 随机化 Opcode 映射表

普通 `make` 使用标准 Zend opcode 编号。`make random-opcode` 在构建运行时重排编号；目前仅支持 PHP 8.4.28，指定 `OPCODE=0` 时也有此限制。其他 PHP 版本可以使用标准编号，通过 `make OPCODE=0` 构建。

```sh
# 随机生成新的种子并构建本机运行时（终端会打印本次使用的 Opcode seed）
make random-opcode

# 指定同一 seed，在本机和 Linux 目标复现映射
make random-opcode OPCODE_SEED=release-a
make random-opcode TARGET=linux/amd64 OPCODE_SEED=release-a
```

构建器会在私有工作副本中通过纯 Python（无需 PHP 解释器、也不修改 `sources/` 下的原始源码）完成以下变换，并重新编译该目标的运行时与配套 `opcode-php` 编译器：

- 在 `0..ZEND_VM_LAST_OPCODE` 范围内按 `OPCODE_SEED` 做确定性重排，固定 `ZEND_NOP = 0` 并保持 PHP 引擎与优化器依赖的连续指令族内部偏移不变；
- 同步重写 `Zend/zend_vm_opcodes.h`、`Zend/zend_vm_opcodes.c` 与 `Zend/zend_vm_execute.h` 的分发表，指令名、标志和处理器与新编号对应，诊断工具仍可按名称查询指令；
- 将 `OPCODE_SEED` 纳入运行时缓存指纹，标准构建与不同种子的随机构建各自独立缓存；构建期探针会自动验证算术、空合并、自增、无栈帧内置函数、闭包和异常等指令。

构建完成后，像平常一样执行 `./packer` 即可，打包器会自动使用同一运行时内的 `opcode-php` 预编译并链接。Zend 将最终映射表的 SHA-256 摘要纳入 OPcache 兼容 ID，加载器会在执行前拒绝使用不同映射编译的镜像。相同 seed 可在相同版本的映射算法和 php-src 上复现编号；镜像仍须与目标平台及运行时配置匹配。发行产物保留 opcode 名称，映射可从二进制中读取。更新后请为需要的目标重新构建运行时。

在 Apple Silicon Mac 的工具目录执行下面的回归。它使用相同的 PHP 和扩展配置，验证两份运行时各自执行成功、交叉加载被拒绝，以及 Zend 按名称查询指令时返回正确编号。

```sh
make random-opcode OPCODE_SEED=test-a
first_runtime=$(cat .build/darwin-arm64/runtime.ready)
make random-opcode OPCODE_SEED=test-b
PACKER_TEST_OTHER_VM=".build/darwin-arm64/$first_runtime" python3 -m unittest discover -s tests -p test_opcode_map.py
```

### Swoole 多进程与 reload 回归

为要测试的目标构建启用 Swoole 和 opcode 的运行时，并安装上文的声明解析器。然后从工具目录执行下列命令，目标参数与构建时一致。

```sh
python3 tests/test_swoole.py --target=darwin/arm64
# Linux 示例：同架构在本机测试，跨平台或跨架构在 Docker 中测试
python3 tests/test_swoole.py --target=linux/amd64
```

测试分别打包默认 opcode 和 `--no-opcode` 两个版本。每次启动两个 worker，各自在 `WorkerStart` 首次加载受保护的控制器。客户端访问两个 worker，然后向 master 发送 `SIGUSR1`，等待 reload 完成并再次请求。它会核对 master PID、两个新 worker 的 PID、方法返回值和正常关闭。要将此项加入统一测试，可执行 `PACKER_TEST_SWOOLE=darwin/arm64 python3 -m unittest discover -s tests`，按实际目标替换平台值。

**可选的二次开发。** 默认 `make` 使用标准 Zend opcode，`make random-opcode` 提供内置的指令编号随机化。若需要进一步提高逆向分析成本，可以在自己的分支中对受保护方法做 opcode 指令插花，或新增自定义私有指令。Hook 已有指令时要考虑同一进程中其他 PHP 代码的执行开销。新增私有指令时需要让编译器生成该指令，并由配套的 VM 实现其语义。采用私有指令的发行版应校验包与运行时的指令版本，并测试业务行为和性能。
