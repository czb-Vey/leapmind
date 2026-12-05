# Isolated M1 baseline only. The default full test compilation remains failed.
$ErrorActionPreference = 'Stop'
$backend = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '../../aitutor-backend-java'))
$temporary = Join-Path $backend '.m1-baseline-pom.xml'
Push-Location $backend
try {
    $doc = [xml](Get-Content -Raw 'pom.xml')
    $ns = [Xml.XmlNamespaceManager]::new($doc.NameTable)
    $ns.AddNamespace('m', 'http://maven.apache.org/POM/4.0.0')
    $config = $doc.SelectSingleNode('/m:project/m:build/m:plugins/m:plugin[m:artifactId="maven-compiler-plugin"]/m:configuration', $ns)
    $excludes = $doc.CreateElement('testExcludes', $doc.DocumentElement.NamespaceURI)
    $entry = $doc.CreateElement('testExclude', $doc.DocumentElement.NamespaceURI)
    $entry.InnerText = '**/PPTSlidesServiceImplTest.java'
    [void]$excludes.AppendChild($entry)
    [void]$config.AppendChild($excludes)
    $doc.Save($temporary)
    & mvn -f $temporary '-Dtest=PracticeControllerInterfaceIntegrationTest,PracticeAnswerRecordMapperSqlTest,PracticeLeaderboardWindowTest,PracticeMistakeM6EventTest,PracticeQuestionImportParserTest,WrongQuestionEventPublisherTest,PlatformContractsTest' test -q
    $result = $LASTEXITCODE
} finally {
    Remove-Item -LiteralPath $temporary -ErrorAction SilentlyContinue
    Pop-Location
}
exit $result
