using System;
using System.IO;
using System.Reflection;
using System.Text;
using System.Web.Script.Serialization;

internal static class Fixture
{
    private static readonly string[] InputOptions = new string[]
    {
        "--interface",
        "--codegen-interface",
        "--shims",
        "--imports",
        "--image",
        "--profile",
        "--source",
        "--object",
        "--input"
    };

    private static int Main(string[] args)
    {
        bool imageBuilder = args.Length > 0 && args[0] == "--shims";
        string operation = imageBuilder
            ? "image-builder"
            : (args.Length > 0 ? args[0] : "");
        string mode = Environment.GetEnvironmentVariable("RATTLE_FIXTURE_MODE") ?? "";
        string crateName = FindOption(args, "--crate-name");
        if (String.IsNullOrEmpty(crateName))
            crateName = imageBuilder ? "image" : "unknown";

        try
        {
            AppendArguments(args);
        }
        catch (Exception exception)
        {
            Console.Error.WriteLine("error: fixture log: " + exception.Message);
            return 2;
        }

        if (mode == "fail")
        {
            Console.Error.WriteLine("error: fixture failure");
            return 23;
        }

        if (mode == "silent")
            return 0;

        string output = FindOption(args, "--output");
        if (String.IsNullOrEmpty(output))
        {
            Console.Error.WriteLine("error: fixture invocation has no --output");
            return 2;
        }

        try
        {
            VerifyInputs(args, imageBuilder);

            byte[] contents;
            if (operation == "link" || imageBuilder)
            {
                contents = mode == "elf" && operation == "link"
                    ? Encoding.ASCII.GetBytes("\u007fELFfixture-link\n")
                    : File.ReadAllBytes(Assembly.GetExecutingAssembly().Location);
            }
            else
            {
                string body = "rattle fixture\noperation=" + operation + "\ncrate=" + crateName + "\n";
                if (mode == "mismatch" && operation == "object" && IsStage5(output))
                    body += "stage5-mismatch\n";
                contents = new UTF8Encoding(false).GetBytes(body);
            }

            string fullOutput = Path.GetFullPath(output);
            string outputDirectory = Path.GetDirectoryName(fullOutput);
            if (!String.IsNullOrEmpty(outputDirectory))
                Directory.CreateDirectory(outputDirectory);
            File.WriteAllBytes(fullOutput, contents);
        }
        catch (Exception exception)
        {
            Console.Error.WriteLine("error: fixture: " + exception.Message);
            return 2;
        }

        if (mode == "diagnostic")
        {
            Console.WriteLine("fixture: " + operation + " " + crateName);
            Console.Error.WriteLine("error: fixture diagnostic");
            return 0;
        }

        Console.WriteLine("fixture: " + operation + " " + crateName);
        return 0;
    }

    private static string FindOption(string[] args, string name)
    {
        for (int index = 0; index + 1 < args.Length; index++)
        {
            if (args[index] == name)
                return args[index + 1];
        }
        return null;
    }

    private static void VerifyInputs(string[] args, bool imageBuilder)
    {
        int first = imageBuilder ? 0 : 1;
        for (int index = first; index < args.Length; index++)
        {
            string argument = args[index];
            if (argument == "--output" || argument == "--crate-name" ||
                argument == "--library-crates")
            {
                index++;
                continue;
            }

            if (IsInputOption(argument))
            {
                if (index + 1 >= args.Length)
                    throw new InvalidOperationException("missing value for " + argument);
                VerifyFile(args[++index]);
                continue;
            }

            if (argument.StartsWith("-", StringComparison.Ordinal))
                continue;

            if (LooksLikePath(argument))
                VerifyFile(argument);
        }
    }

    private static bool IsInputOption(string argument)
    {
        for (int index = 0; index < InputOptions.Length; index++)
        {
            if (InputOptions[index] == argument)
                return true;
        }
        return false;
    }

    private static bool LooksLikePath(string value)
    {
        if (value.IndexOf('/') >= 0 || value.IndexOf('\\') >= 0)
            return true;

        string[] extensions = new string[]
        {
            ".rt", ".object", ".interface", ".codegen-interface", ".bodies",
            ".o", ".obj", ".so", ".rlib", ".exe", ".txt", ".json"
        };
        for (int index = 0; index < extensions.Length; index++)
        {
            if (value.EndsWith(extensions[index], StringComparison.OrdinalIgnoreCase))
                return true;
        }
        return false;
    }

    private static void VerifyFile(string path)
    {
        if (!File.Exists(path))
            throw new FileNotFoundException("fixture input does not exist: " + path, path);
    }

    private static bool IsStage5(string output)
    {
        return HasStage5Segment(Directory.GetCurrentDirectory()) || HasStage5Segment(output);
    }

    private static bool HasStage5Segment(string path)
    {
        string[] parts = path.Split(new char[] { '/', '\\' }, StringSplitOptions.RemoveEmptyEntries);
        for (int index = 0; index < parts.Length; index++)
        {
            if (String.Equals(parts[index], "stage5", StringComparison.OrdinalIgnoreCase))
                return true;
        }
        return false;
    }

    private static void AppendArguments(string[] args)
    {
        string logPath = Environment.GetEnvironmentVariable("RATTLE_FIXTURE_LOG");
        if (String.IsNullOrEmpty(logPath))
            return;

        string json = new JavaScriptSerializer().Serialize(args);

        string fullPath = Path.GetFullPath(logPath);
        string parent = Path.GetDirectoryName(fullPath);
        if (!String.IsNullOrEmpty(parent))
            Directory.CreateDirectory(parent);

        using (FileStream stream = new FileStream(fullPath, FileMode.Append, FileAccess.Write, FileShare.Read))
        using (StreamWriter writer = new StreamWriter(stream, new UTF8Encoding(false)))
        {
            writer.WriteLine(json);
        }
    }
}
