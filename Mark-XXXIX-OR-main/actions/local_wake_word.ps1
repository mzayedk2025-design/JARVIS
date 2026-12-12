$ErrorActionPreference = "Stop"
$listener = $null

try {
    Add-Type -AssemblyName System.Speech
    $speechAssembly = [System.Speech.Recognition.SpeechRecognitionEngine].Assembly.Location
    $source = @'
using System;
using System.Globalization;
using System.Speech.Recognition;

public sealed class JarvisLocalWakeWordRecognizer : IDisposable
{
    private readonly SpeechRecognitionEngine engine;
    private bool started;

    public JarvisLocalWakeWordRecognizer()
    {
        CultureInfo culture = CultureInfo.GetCultureInfo("en-US");
        engine = new SpeechRecognitionEngine(culture);

        GrammarBuilder phrase = new GrammarBuilder();
        phrase.Culture = culture;
        phrase.Append("Jarvis");
        engine.LoadGrammar(new Grammar(phrase));
        engine.SpeechRecognized += OnSpeechRecognized;
        engine.SetInputToDefaultAudioDevice();
    }

    public void Start()
    {
        engine.RecognizeAsync(RecognizeMode.Multiple);
        started = true;
    }

    private static void OnSpeechRecognized(object sender, SpeechRecognizedEventArgs args)
    {
        if (String.Equals(args.Result.Text, "Jarvis", StringComparison.OrdinalIgnoreCase)
            && args.Result.Confidence >= 0.55f)
        {
            Console.Out.WriteLine("WAKE");
            Console.Out.Flush();
        }
    }

    public void Dispose()
    {
        engine.SpeechRecognized -= OnSpeechRecognized;
        if (started)
        {
            engine.RecognizeAsyncCancel();
        }
        engine.Dispose();
    }
}
'@
    Add-Type -TypeDefinition $source -ReferencedAssemblies $speechAssembly
    $listener = New-Object JarvisLocalWakeWordRecognizer
    $listener.Start()
    [Console]::Out.WriteLine("READY")
    [Console]::Out.Flush()

    while (($command = [Console]::In.ReadLine()) -ne $null) {
        if ($command -eq "STOP") {
            break
        }
    }
}
catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
}
finally {
    if ($listener -ne $null) {
        $listener.Dispose()
    }
}

[Console]::Out.WriteLine("STOPPED")
[Console]::Out.Flush()
