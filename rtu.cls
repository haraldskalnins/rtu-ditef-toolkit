%% rtu.cls -- RTU DITEF study-completion work (bakalaura/maģistra darbs, diplomdarbs,
%% kvalifikācijas darbs) following "Studiju noslēguma darba noformēšanas norādījumi" (2025).
%% Compile with XeLaTeX or LuaLaTeX.  Options: english, numeric (numbered [1] citations).
\NeedsTeXFormat{LaTeX2e}
\ProvidesClass{rtu}[2026/11/29 v1.0 RTU DITEF thesis class]
\RequirePackage{etoolbox}
\newbool{rtu@english}\newbool{rtu@numeric}\newbool{rtu@ieee}
\DeclareOption{english}{\booltrue{rtu@english}}
\DeclareOption{numeric}{\booltrue{rtu@numeric}}
\DeclareOption{ieee}{\booltrue{rtu@ieee}}
\DeclareOption*{\ClassWarning{rtu}{Unknown option `\CurrentOption'}}
\ProcessOptions\relax
\LoadClass[a4paper,12pt]{report}

%% ---- Page (sec. 1): A4, margins 3.18 cm L/R, 2.54 cm T/B ----------------------------
\RequirePackage[a4paper,left=3.18cm,right=3.18cm,top=2.54cm,bottom=2.54cm]{geometry}

%% ---- Fonts: Times New Roman (fallback: metric-compatible TeX Gyre Termes) -----------
\RequirePackage{fontspec}
\IfFontExistsTF{Times New Roman}{\setmainfont{Times New Roman}}{\setmainfont{TeX Gyre Termes}}
\IfFontExistsTF{Arial Narrow}{\setmonofont{Arial Narrow}[Scale=1]}{%
  \IfFontExistsTF{Liberation Sans Narrow}{\setmonofont{Liberation Sans Narrow}}{%
    \setmonofont{TeX Gyre Heros Cn}}}
\RequirePackage{unicode-math}
\RequirePackage{polyglossia}
\ifbool{rtu@english}{\setmainlanguage{english}}{\setmainlanguage{latvian}\setotherlanguage{english}}
\RequirePackage{fvextra}
\RequirePackage{csquotes}

%% ---- Labels ------------------------------------------------------------------------
\ifbool{rtu@english}{%
  \newcommand{\rtu@figlabel}[1]{Fig.~#1.}
  \newcommand{\rtu@tablabel}[1]{Table~#1.}
  \newcommand{\rtu@applabel}[1]{Appendix~#1}
  \newcommand{\rtu@appsingle}{Appendix}
  \newcommand{\rtu@where}{where}
  \newcommand{\rtu@contents}{Contents}
}{%
  \newcommand{\rtu@figlabel}[1]{#1.~att.}
  \newcommand{\rtu@tablabel}[1]{#1.~tabula}
  \newcommand{\rtu@applabel}[1]{#1.~pielikums}
  \newcommand{\rtu@appsingle}{Pielikums}
  \newcommand{\rtu@where}{kur}
  \newcommand{\rtu@contents}{Saturs}
}

%% ---- Text (sec. 4): 12 pt, 1.5 spacing, justified, 1 cm indent, no hyphenation -------
%% Word's "1.5 lines" for 12 pt Times is ~20.7 pt, i.e. 1.43 x LaTeX's 14.5 pt baselineskip.
\renewcommand{\baselinestretch}{1.43}
\setlength{\parindent}{1cm}
\setlength{\parskip}{0pt}
\RequirePackage{indentfirst}
\raggedbottom
\clubpenalty=10000 \widowpenalty=10000 \displaywidowpenalty=10000
\frenchspacing\postdisplaypenalty=10000 \tolerance=2000 \emergencystretch=3em
\AtBeginDocument{\hyphenpenalty=10000 \exhyphenpenalty=10000 }

%% ---- Page numbers: bottom centre, 12 pt, no dashes; title page uses \thispagestyle{empty}
\RequirePackage{fancyhdr}
\fancypagestyle{plain}{\fancyhf{}\renewcommand{\headrulewidth}{0pt}%
  \fancyfoot[C]{\normalfont\fontsize{12}{14}\selectfont\thepage}}
\pagestyle{plain}

%% ---- Headings (sec. 3) ---------------------------------------------------------------
\RequirePackage[nobottomtitles*]{titlesec}
\setcounter{secnumdepth}{3}\setcounter{tocdepth}{3}
\titleformat{\chapter}[block]{\normalfont\bfseries\fontsize{14}{17}\selectfont\centering}
  {\thechapter.}{0.5em}{\MakeUppercase}
\titlespacing*{\chapter}{0pt}{0pt}{12pt}
\titleformat{\section}[block]{\normalfont\bfseries\fontsize{14}{17}\selectfont\centering}
  {\thesection.}{0.5em}{}
\titlespacing*{\section}{0pt}{12pt}{12pt}
\titleformat{\subsection}[block]{\normalfont\bfseries\fontsize{12}{14.5}\selectfont\centering}
  {\thesubsection.}{0.5em}{}
\titlespacing*{\subsection}{0pt}{12pt}{12pt}
\renewcommand{\bottomtitlespace}{.12\textheight}

%% Unnumbered chapter that appears in the table of contents (IEVADS, ...)
\newcommand{\rtuunnumchapter}[1]{\chapter*{#1}\phantomsection\addcontentsline{toc}{chapter}{#1}}
%% Unnumbered chapter that does NOT appear in the table of contents (ANOTĀCIJA, ABSTRACT, SATURS)
\newcommand{\rtuplainchapter}[1]{\chapter*{#1}}

%% ---- Table of contents (appendix 4): three levels, page numbers right ----------------
\RequirePackage{titletoc}
\titlecontents{chapter}[0pt]{\addvspace{3pt}\normalfont}
  {\thecontentslabel.\ \MakeUppercase}{\MakeUppercase}{\hfill\contentspage}
\titlecontents{section}[1.5em]{\normalfont}{\thecontentslabel.\ }{}{\hfill\contentspage}
\titlecontents{subsection}[3em]{\normalfont}{\thecontentslabel.\ }{}{\hfill\contentspage}
\titlecontents{appentry}[1.5em]{\normalfont}{}{}{}
\newcommand{\rtutoc}{\rtuplainchapter{\rtu@contents}\@starttoc{toc}}

%% ---- Lists (sec. 4): symbol at 1.9 cm, text +0.63 cm, deeper levels +0.63 cm -----------
\RequirePackage{enumitem}
\setlist{topsep=0pt,partopsep=0pt,itemsep=0pt,parsep=0pt,align=left,labelsep=0pt,labelwidth=0.63cm}
\setlist[1]{leftmargin=2.53cm}
\setlist[2,3,4]{leftmargin=0.63cm}

%% ---- Figures (sec. 5) ----------------------------------------------------------------
\RequirePackage{graphicx,float,xcolor}
\RequirePackage{caption}
\DeclareCaptionLabelFormat{rtufig}{\rtu@figlabel{#2}}
\captionsetup[figure]{labelformat=rtufig,labelsep=space,font={bf,stretch=1},
  justification=centering,singlelinecheck=false,skip=6pt}
\setlength{\intextsep}{12pt}\setlength{\floatsep}{12pt}\setlength{\textfloatsep}{12pt}
\newcommand{\rtufignote}[1]{\par\nopagebreak{\centering\fontsize{10}{12}\selectfont #1\par}\vspace{6pt}}

%% ---- Tables (sec. 6): number right, bold title centred, 11 pt content ------------------
\RequirePackage{array,tabularx}
\RequirePackage{needspace}
\newcommand{\rtutablecaption}[1]{%
  \par\Needspace{6\baselineskip}\vspace{12pt}%
  \refstepcounter{table}%
  {\raggedleft\bfseries\rtu@tablabel{\thetable}\par}%
  {\centering\bfseries #1\par}\vspace{6pt}\nopagebreak}
\newenvironment{rtutablebody}{\begingroup\centering\renewcommand{\baselinestretch}{1}%
  \fontsize{11}{12.65}\selectfont\renewcommand{\arraystretch}{1.15}}{\par\endgroup}
\newcommand{\rtutablenote}[1]{\par\nopagebreak\vspace{3pt}{\centering\fontsize{10}{12}\selectfont #1\par}\vspace{6pt}}
\newcommand{\rtuafter}{\vspace{12pt}}

%% ---- Formulas (sec. 7): centred, number (7.1.) at right, 12 pt before ------------------
\RequirePackage{amsmath}
\numberwithin{equation}{chapter}

\def\tagform@#1{\maketag@@@{(\ignorespaces#1.\unskip\@@italiccorr)}}

\setlength{\abovedisplayskip}{12pt}\setlength{\abovedisplayshortskip}{12pt}
\setlength{\belowdisplayskip}{0pt}\setlength{\belowdisplayshortskip}{0pt}
\newcommand{\rtuwhereword}{\rtu@where}

%% ---- Code (sec. 7): Arial Narrow 11 pt (8-11 allowed), extra 1 cm each side -----------
\newcommand{\rtucodesize}{\fontsize{11}{12.5}\selectfont}

%% ---- Bibliography (sec. 10): author-year (preferred) or numeric --------------------------
%% Styles: iso = ISO 690 (default; an international style the guidelines allow), ieee (numeric only).
%% To use another biblatex style (APA, Chicago ...) change the style= options below.
\ifbool{rtu@numeric}{%
  \ifbool{rtu@ieee}{\def\rtu@bibstyle{ieee}}{\def\rtu@bibstyle{iso-numeric}}
  \RequirePackage[backend=biber,style=\rtu@bibstyle,sorting=none,maxbibnames=4,minbibnames=4,
    maxcitenames=2,mincitenames=2]{biblatex}
}{%
  \RequirePackage[backend=biber,style=iso-authoryear,sorting=nyt,maxbibnames=4,minbibnames=4,
    maxcitenames=2,mincitenames=2,uniquelist=false,autolang=none]{biblatex}
  \DeclareDelimFormat[cite,parencite,textcite]{finalnamedelim}{\addspace\&\space}
  \DeclareDelimFormat[bib,biblist]{finalnamedelim}{\addcomma\space}
  \DeclareDelimFormat[cite,parencite,textcite]{multinamedelim}{\addcomma\space}
  \renewcommand*{\nameyeardelim}{\addcomma\space}
}
\ifbool{rtu@english}{}{%
  \DefineBibliographyStrings{english}{andothers={u.\,c.},in={No}}}
\RequirePackage{xurl}
\setlength{\bibhang}{1cm}
\setlength{\bibitemsep}{0pt}
\renewcommand*{\bibfont}{\normalfont\raggedright}

%% ---- Appendices (sec. 12) -----------------------------------------------------------------
\newcounter{rtuapp}\newcounter{rtudwg}
\newcommand{\rtuappmode}{%
  \renewcommand{\thefigure}{P\thertuapp.\arabic{figure}}%
  \renewcommand{\thetable}{P\thertuapp.\arabic{table}}%
  \renewcommand{\theequation}{P\thertuapp.\arabic{equation}}}
\newcommand{\rtuappdivider}[1]{\clearpage\phantomsection\addcontentsline{toc}{chapter}{#1}%
  \null\vfill{\centering\bfseries\fontsize{22}{26}\selectfont\MakeUppercase{#1}\par}\vfill\clearpage}
\newcommand{\rtuappendix}[1]{\clearpage\refstepcounter{rtuapp}\rtuappmode
  \setcounter{figure}{0}\setcounter{table}{0}\setcounter{equation}{0}%
  \addcontentsline{toc}{appentry}{\rtu@applabel{\thertuapp}. #1}%
  {\raggedleft\bfseries\rtu@applabel{\thertuapp}\par}\vspace{12pt}%
  {\centering\bfseries #1\par}\vspace{12pt}}
\newcommand{\rtuappendixsingle}[1]{\clearpage\refstepcounter{rtuapp}\rtuappmode
  \setcounter{figure}{0}\setcounter{table}{0}\setcounter{equation}{0}%
  \addcontentsline{toc}{chapter}{\rtu@appsingle. #1}%
  {\raggedleft\bfseries\rtu@appsingle\par}\vspace{12pt}%
  {\centering\bfseries #1\par}\vspace{12pt}}

%% ---- Front pages -------------------------------------------------------------------------
%% #1 institute  #2 author  #3 programme line  #4 TITLE  #5 WORK TYPE  #6 supervisor role  #7 supervisor name  #8 year
%% (fixed strings are passed in from the template so the class stays language-neutral)
\newcommand{\rtutitlepage}[9]{\clearpage\rtufollow{meta}\thispagestyle{empty}\begingroup
  \renewcommand{\baselinestretch}{1}\centering\parindent=0pt
  {\bfseries\fontsize{16}{19}\selectfont #1\par}% university
  {\fontsize{15}{18}\selectfont #2\par}% faculty
  {\fontsize{14}{17}\selectfont #3\par}% institute
  \vfill
  {\bfseries\fontsize{16}{19}\selectfont #4\par}% author
  {\fontsize{12}{14.5}\selectfont #5\par}% programme
  \vfill
  {\bfseries\fontsize{24}{29}\selectfont\MakeUppercase{#6}\par}% title
  \vspace{12pt}
  {\bfseries\fontsize{16}{19}\selectfont\MakeUppercase{#7}\par}% work type
  \vfill
  {\raggedleft\fontsize{12}{14.5}\selectfont #8\par}% supervisor role
  {\raggedleft\fontsize{16}{19}\selectfont #9\par}% supervisor name
  \vfill
  \endgroup}
\newcommand{\rtutitleyear}[1]{{\centering\fontsize{16}{19}\selectfont #1\par}}
%% ---- Hyperlinks: invisible, black (printed/PDF-signed work) ------------------------------------
\RequirePackage[hidelinks,bookmarksnumbered]{hyperref}
\newcommand{\rtufollow}[1]{\Hy@raisedlink{\hypertarget{rtu-follow-#1}{}}}

%% ---- Source-code listings via fvextra -------------------------------------------------------------
\fvset{breaklines=true,breakanywhere=true,xleftmargin=1cm,xrightmargin=1cm}
\endinput
