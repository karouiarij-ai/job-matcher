%================ TekUP PFE class (English) ================%
% Cleaned version of the ISI/TekUP "isipfe" template class: %
% same page layout, chapter heads, captions and headers,    %
% without the packages that break compilation (pstricks,    %
% Arabic babel, biblatex with a stale bibtex backend).      %
%===========================================================%
\NeedsTeXFormat{LaTeX2e}
\ProvidesClass{tpl/tekuppfe}[2026/11/06 TekUP PFE LaTeX Class (English)]

\RequirePackage{ifthen}
\newboolean{isBinomal}\setboolean{isBinomal}{false}
\DeclareOption{isBinomal}{\setboolean{isBinomal}{true}}
\ProcessOptions\relax

\LoadClass[11pt,a4paper,oneside]{book}

%------------------ Page layout (as in the template) ------------------%
\RequirePackage[a4paper,top=20mm,bottom=20mm,left=22mm,right=22mm,
                headheight=16pt,headsep=0.2in,footskip=12mm,includehead,includefoot]{geometry}
\renewcommand\floatpagefraction{0.8}
\brokenpenalty=10000

%------------------ Language and fonts ------------------%
\RequirePackage[utf8]{inputenc}
\RequirePackage[T1]{fontenc}
\RequirePackage[english]{babel}
\RequirePackage{lmodern}
\RequirePackage{microtype}
\RequirePackage{csquotes}

%------------------ Spacing ------------------%
\RequirePackage[none]{hyphenat}          % no hyphenation, as in the template
\RequirePackage{setspace}
\setstretch{1.6}
\setlength{\parindent}{12mm}
\setlength{\emergencystretch}{3em} % lets justified lines breathe, since hyphenation is off

\RequirePackage{titlesec}
\titlespacing*{\section}{7mm}{12pt}{8pt}
\titlespacing*{\subsection}{15mm}{12pt}{8pt}
\titlespacing*{\subsubsection}{18mm}{12pt}{6pt}

%------------------ Colours ------------------%
\RequirePackage[table]{xcolor}
\definecolor{isiBlue}{RGB}{31, 78, 121}

%------------------ Chapter contents ("mini table of contents") ------------------%
\RequirePackage[english]{minitoc}
\mtcsettitle{minitoc}{Contents}
\setcounter{minitocdepth}{2}
\mtcsetrules{minitoc}{off}
\mtcsetoffset{minitoc}{-1.0em}
% section numbers without the chapter prefix in the chapter contents
\newcommand{\filterminitoc}[1]{#1}
\renewcommand{\thesection}{\csname filterminitoc \endcsname{\thechapter.}\arabic{section}}
\newcommand{\minitocsection}{\begingroup\renewcommand{\filterminitoc}[1]{}%
  \ifdefined\hypersetup\hypersetup{linkcolor=black}\fi\minitoc\endgroup}

%------------------ Chapter heads (template style) ------------------%
\makeatletter
\def\thickhrulefill{\leavevmode \leaders \hrule height 1.2ex \hfill \kern \z@}
\def\@makechapterhead#1{%
    \vspace*{30\p@}%
    {\parindent \z@ \centering \reset@font
        \thickhrulefill\quad
        {\bfseries\itshape\large \@chapapp{} \thechapter}
        \quad \thickhrulefill
        \par\nobreak
        \vspace*{10\p@}%
        \interlinepenalty\@M
        \hrule
        \vspace*{10\p@}%
        \Huge \bfseries #1 \par\nobreak
        \par
        \vspace*{10\p@}%
        \hrule
        \vskip 50\p@
    }
    \minitocsection
    \thispagestyle{empty}%
    \newpage
}
\def\@makeschapterhead#1{\hbox{%
    \huge\hbox{\textbf{#1}}%
}\par\vskip 1cm}
\makeatother

%------------------ Captions ------------------%
\RequirePackage{caption}
\captionsetup[table]{labelfont=bf, name=Table, justification=centering,
  singlelinecheck=false, labelsep=colon, skip=\medskipamount}
\captionsetup[figure]{labelfont=bf, name=Figure, justification=centering,
  singlelinecheck=false, labelsep=colon, skip=\medskipamount}

%------------------ Headers and footers ------------------%
\RequirePackage{fancyhdr}
\fancyhf{}
\renewcommand{\headrulewidth}{0.3pt}
\renewcommand{\footrulewidth}{0.3pt}
\pagestyle{fancy}
\lhead{\nouppercase{\leftmark}}
\rfoot{\thepage}

\fancypagestyle{frontmatter}{%
  \fancyhf{}%
  \renewcommand{\footrulewidth}{0.3pt}%
  \renewcommand{\headrulewidth}{0pt}%
  \fancyfoot[R]{\footnotesize \thepage}}
\fancypagestyle{plain}{%
  \fancyhf{}%
  \renewcommand{\footrulewidth}{0.3pt}%
  \renewcommand{\headrulewidth}{0pt}%
  \fancyfoot[C]{\footnotesize \thepage}}
\makeatletter
\fancypagestyle{cover}{%
  \fancyhf{}%
  \renewcommand{\footrulewidth}{0pt}%
  \renewcommand{\headrulewidth}{0pt}%
  \fancyfoot[C]{Academic Year \@collegeYear}}
\makeatother
\fancypagestyle{backcover}{%
  \fancyhf{}%
  \renewcommand{\footrulewidth}{0pt}%
  \renewcommand{\headrulewidth}{0pt}}

%------------------ Acronym list (template style) ------------------%
\RequirePackage{enumitem}
\RequirePackage{datatool}
\newcommand{\sortitem}[2][\relax]{%
  \DTLnewrow{list}%
  \DTLnewdbentry{list}{sortlabel}{#1}%
  \DTLnewdbentry{list}{description}{%
      \begin{minipage}[t]{0.12\columnwidth}\textbf{#1}\end{minipage}%
      \begin{minipage}[t]{0.05\columnwidth}\textbf{=}\end{minipage}%
      \begin{minipage}[t]{0.78\columnwidth}#2\end{minipage}}}
\newenvironment{acronyms}{%
  \DTLifdbexists{list}{\DTLcleardb{list}}{\DTLnewdb{list}}%
}{%
  \DTLsort{sortlabel}{list}%
  \begin{itemize}[label={}, leftmargin=0pt, labelsep=0pt, labelwidth=0pt, itemsep=2pt]%
    \DTLforeach*{list}{\theDesc=description}{\item \theDesc}%
  \end{itemize}}

%------------------ Graphics and boxes ------------------%
\RequirePackage{graphicx}
\RequirePackage{float}
\RequirePackage{tcolorbox}
\RequirePackage{afterpage}
