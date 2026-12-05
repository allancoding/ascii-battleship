using System;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;

internal static class PortableLauncher
{
    [DllImport("user32.dll", CharSet = CharSet.Unicode, EntryPoint = "MessageBoxW")]
    private static extern int MessageBox(IntPtr window, string text, string caption, uint type);

    private static int Main()
    {
        try
        {
            return Run();
        }
        catch (IOException error)
        {
            return ShowError(error);
        }
        catch (InvalidDataException error)
        {
            return ShowError(error);
        }
        catch (UnauthorizedAccessException error)
        {
            return ShowError(error);
        }
        catch (CryptographicException error)
        {
            return ShowError(error);
        }
        catch (Win32Exception error)
        {
            return ShowError(error);
        }
        catch (InvalidOperationException error)
        {
            return ShowError(error);
        }
    }

    private static int Run()
    {
        Assembly assembly = Assembly.GetExecutingAssembly();
        string appName;
        string version;
        using (Stream stream = GetResource(assembly, "portable-config.txt"))
        using (StreamReader reader = new StreamReader(stream))
        {
            appName = reader.ReadLine();
            version = reader.ReadLine();
        }

        if (String.IsNullOrWhiteSpace(appName) || String.IsNullOrWhiteSpace(version))
        {
            throw new InvalidDataException("The portable application configuration is incomplete.");
        }

        byte[] archiveBytes = ReadResource(assembly, "portable.zip");
        string archiveHash = GetHash(archiveBytes);
        string cacheRoot = Path.Combine(Path.GetTempPath(), appName + "-" + version);
        string appDirectory = Path.Combine(cacheRoot, appName);
        string appPath = Path.Combine(appDirectory, appName + ".exe");
        string markerPath = Path.Combine(cacheRoot, ".portable-sha256");
        bool refresh = !File.Exists(appPath) || !File.Exists(markerPath);

        if (!refresh)
        {
            refresh = !String.Equals(
                File.ReadAllText(markerPath).Trim(),
                archiveHash,
                StringComparison.OrdinalIgnoreCase
            );
        }

        if (refresh)
        {
            if (Directory.Exists(cacheRoot))
            {
                Directory.Delete(cacheRoot, true);
            }

            Directory.CreateDirectory(cacheRoot);
            ExtractArchive(archiveBytes, cacheRoot);
            File.WriteAllText(markerPath, archiveHash);
        }

        if (!File.Exists(appPath))
        {
            throw new FileNotFoundException("The packaged game launcher was not found.", appPath);
        }

        ProcessStartInfo startInfo = new ProcessStartInfo(appPath);
        startInfo.WorkingDirectory = appDirectory;
        startInfo.UseShellExecute = true;
        using (Process game = Process.Start(startInfo))
        {
            if (game == null)
            {
                throw new InvalidOperationException("Windows could not start the packaged game.");
            }

            game.WaitForExit();
            return game.ExitCode;
        }
    }

    private static Stream GetResource(Assembly assembly, string name)
    {
        Stream resource = assembly.GetManifestResourceStream(name);
        if (resource == null)
        {
            throw new InvalidDataException("The portable package is missing " + name + ".");
        }

        return resource;
    }

    private static byte[] ReadResource(Assembly assembly, string name)
    {
        using (Stream resource = GetResource(assembly, name))
        using (MemoryStream output = new MemoryStream())
        {
            resource.CopyTo(output);
            return output.ToArray();
        }
    }

    private static string GetHash(byte[] bytes)
    {
        using (SHA256 sha = SHA256.Create())
        {
            return BitConverter.ToString(sha.ComputeHash(bytes)).Replace("-", "");
        }
    }

    private static void ExtractArchive(byte[] bytes, string destinationRoot)
    {
        string root = Path.GetFullPath(destinationRoot)
            .TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar)
            + Path.DirectorySeparatorChar;

        using (MemoryStream stream = new MemoryStream(bytes))
        using (ZipArchive archive = new ZipArchive(stream, ZipArchiveMode.Read))
        {
            foreach (ZipArchiveEntry entry in archive.Entries)
            {
                string relativePath = entry.FullName.Replace('/', Path.DirectorySeparatorChar);
                string destination = Path.GetFullPath(Path.Combine(root, relativePath));
                if (!destination.StartsWith(root, StringComparison.OrdinalIgnoreCase))
                {
                    throw new InvalidDataException("The portable archive contains an invalid path.");
                }

                string directory = Path.GetDirectoryName(destination);
                Directory.CreateDirectory(directory);
                using (Stream input = entry.Open())
                using (FileStream output = new FileStream(
                    destination, FileMode.Create, FileAccess.Write, FileShare.None
                ))
                {
                    input.CopyTo(output);
                }
            }
        }
    }

    private static int ShowError(Exception error)
    {
        MessageBox(
            IntPtr.Zero,
            "ASCII Battleship could not start the portable game.\n\n" + error.Message,
            "ASCII Battleship Portable",
            0x10
        );
        return 1;
    }
}
